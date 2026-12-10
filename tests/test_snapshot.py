"""证据快照与日志行号的离线单测。

和 test_validation.py 一样，从 backend/main.py 抽取纯函数执行，
避免测试依赖 FastAPI/uvicorn/Mininet。

运行：python3 -m unittest discover -s tests
"""

import ast
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from backend.diagnostics import correlated_events

MAIN_PATH = Path(__file__).resolve().parent.parent / "backend" / "main.py"
WANTED_FUNCS = {
    "strip_ansi",
    "tail_lines_numbered",
    "collect_evidence",
    "latest_analysis_for",
}
WANTED_NAMES = {"ANSI_RE", "LOG_TAIL_BYTES"}


def load_namespace():
    tree = ast.parse(MAIN_PATH.read_text(encoding="utf-8"))
    body = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = {item.id for item in node.targets if isinstance(item, ast.Name)}
            if names & WANTED_NAMES:
                body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in WANTED_FUNCS:
            body.append(node)

    namespace = {
        "correlated_events": correlated_events,
        "re": re,
        "os": os,
        "Path": Path,
        "json": json,
        "now": lambda: "2026-01-01T00:00:00",
    }
    exec(
        compile(ast.Module(body=body, type_ignores=[]), str(MAIN_PATH), "exec"),
        namespace,
    )
    return namespace


class TailLinesNumberedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load_namespace()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content):
        path = self.dir / name
        if isinstance(content, bytes):
            data = content
        else:
            data = content.encode("utf-8")
        path.write_bytes(data)
        return path

    def tail(self, path, max_lines, max_bytes=1024):
        return self.ns["tail_lines_numbered"](path, max_lines, max_bytes)

    def test_small_file_keeps_absolute_numbers(self):
        path = self.write("small.log", "a\nb\nc\n")
        lines, truncated = self.tail(path, 10)
        self.assertEqual(lines, [(1, "a"), (2, "b"), (3, "c")])
        self.assertFalse(truncated)

    def test_file_without_trailing_newline(self):
        path = self.write("no-newline.log", "a\nb")
        lines, truncated = self.tail(path, 10)
        self.assertEqual(lines, [(1, "a"), (2, "b")])
        self.assertFalse(truncated)

    def test_truncated_mid_line_drops_partial_and_keeps_numbering(self):
        path = self.write("mid.log", "aaaa\nbbbb\ncccc\n")
        lines, truncated = self.tail(path, 10, max_bytes=9)
        self.assertEqual(lines, [(3, "cccc")])
        self.assertTrue(truncated)

    def test_truncated_on_line_boundary(self):
        path = self.write("boundary.log", "aaaa\nbbbb\ncccc\n")
        lines, truncated = self.tail(path, 10, max_bytes=10)
        self.assertEqual(lines, [(2, "bbbb"), (3, "cccc")])
        self.assertTrue(truncated)

    def test_max_lines_keeps_last_lines_and_numbers(self):
        content = "\n".join(f"l{index}" for index in range(1, 11)) + "\n"
        path = self.write("many.log", content)
        lines, truncated = self.tail(path, 3)
        self.assertEqual(lines, [(8, "l8"), (9, "l9"), (10, "l10")])
        self.assertTrue(truncated)

    def test_ansi_codes_are_stripped(self):
        path = self.write("ansi.log", "\x1b[31mred\x1b[0m\nx\n")
        lines, truncated = self.tail(path, 10)
        self.assertEqual(lines, [(1, "red"), (2, "x")])
        self.assertFalse(truncated)

    def test_missing_file(self):
        lines, truncated = self.tail(self.dir / "missing.log", 10)
        self.assertEqual(lines, [])
        self.assertFalse(truncated)

    def test_zero_max_lines(self):
        path = self.write("small.log", "a\n")
        lines, truncated = self.tail(path, 0)
        self.assertEqual(lines, [])
        self.assertFalse(truncated)


class CollectEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load_namespace()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_has_numbered_logs_and_parsed_events(self):
        ryu = self.dir / "ryu.log"
        ryu.write_bytes(b"line one\nline two\nline three\n")
        events = self.dir / "events.jsonl"
        events.write_bytes(
            (json.dumps({"event": "switch_connect"}) + "\n").encode("utf-8")
            + (json.dumps({"event": "ofp_error"}) + "\n").encode("utf-8")
            + b"not-json\n"
        )
        self.ns["RYU_LOG"] = ryu
        self.ns["RYU_EVENTS_LOG"] = events

        snapshot = self.ns["collect_evidence"](
            {"id": 7, "type": "link_down"},
            {"switches": []},
            {"received": 0, "total": 6},
            ["warn"],
        )

        self.assertEqual(snapshot["captured_at"], "2026-01-01T00:00:00")
        self.assertEqual(snapshot["event"]["id"], 7)
        self.assertEqual(snapshot["warnings"], ["warn"])
        self.assertEqual(
            snapshot["ryu_log"]["lines"],
            [
                {"line_no": 1, "text": "line one"},
                {"line_no": 2, "text": "line two"},
                {"line_no": 3, "text": "line three"},
            ],
        )
        items = snapshot["structured_events"]["items"]
        self.assertEqual([item["line_no"] for item in items], [1, 2])
        self.assertEqual(items[0]["event"]["event"], "switch_connect")
        self.assertEqual(items[1]["event"]["event"], "ofp_error")
        self.assertFalse(snapshot["structured_events"]["truncated"])


class LatestAnalysisSnapshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = load_namespace()
        cls.latest = staticmethod(cls.ns["latest_analysis_for"])

    def make_conn(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                fault_type TEXT NOT NULL,
                confidence REAL NOT NULL,
                root_cause TEXT NOT NULL,
                evidence TEXT NOT NULL,
                suggestions TEXT NOT NULL,
                verification TEXT,
                source TEXT,
                snapshot TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO analyses(
                event_id, fault_type, confidence, root_cause,
                evidence, suggestions, verification, source, snapshot, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                "link_down",
                0.9,
                "链路断开",
                "[]",
                "[]",
                '["pingall"]',
                "llm",
                json.dumps({"x": 1}),
                "2026-01-01T00:00:00",
            ),
        )
        return conn

    def test_light_response_excludes_snapshot(self):
        result = self.latest(self.make_conn(), 1)
        self.assertNotIn("snapshot", result)
        self.assertEqual(result["fault_type"], "link_down")

    def test_detail_response_includes_snapshot(self):
        result = self.latest(self.make_conn(), 1, include_snapshot=True)
        self.assertEqual(result["snapshot"], {"x": 1})

    def test_invalid_snapshot_returns_none(self):
        conn = self.make_conn()
        conn.execute("UPDATE analyses SET snapshot = 'not-json'")
        result = self.latest(conn, 1, include_snapshot=True)
        self.assertIsNone(result["snapshot"])

    def test_missing_event_returns_none(self):
        self.assertIsNone(self.latest(self.make_conn(), 999, include_snapshot=True))


if __name__ == "__main__":
    unittest.main()
