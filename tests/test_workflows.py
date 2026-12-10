"""Exercise real FastAPI routes and SQLite with only external services replaced."""

import copy
import importlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bootstrap = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {"NETHELPER_DB_PATH": str(Path(cls.bootstrap.name) / "init.db")}):
            cls.main = importlib.import_module("backend.main")
        cls.actual_llm = staticmethod(cls.main.analyze_with_llm)
        cls.actual_control_post = staticmethod(cls.main.control_post)

    @classmethod
    def tearDownClass(cls):
        cls.bootstrap.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        directory = Path(self.tmp.name)
        for name, value in (("DB_PATH", directory / "test.db"), ("RYU_LOG", directory / "ryu.log"),
                            ("RYU_EVENTS_LOG", directory / "events.jsonl")):
            p = patch.object(self.main, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.main.RYU_LOG.write_text("baseline\n", encoding="utf-8")
        self.main.RYU_EVENTS_LOG.write_text("", encoding="utf-8")
        self.main.init_db()
        self.topo = {"available": True,
                     "switches": [{"name": "s1", "dpid": "0000000000000001", "connected": True},
                                  {"name": "s2", "dpid": "0000000000000002", "connected": True}],
                     "hosts": [{"name": "h1", "status": "up"}],
                     "links": [{"src": "s1", "dst": "s2", "status": "up"}]}
        self.ping = {"available": True, "complete": True, "received": 2, "total": 2,
                     "dropped": 0, "dropped_percent": 0, "results": []}

        def get(path, **kwargs):
            if path == "/snapshot":
                return {"ping": copy.deepcopy(self.ping), "topology": copy.deepcopy(self.topo)}
            return {"topology": copy.deepcopy(self.topo)}

        def post(path, payload, **kwargs):
            if path.startswith("/link/"):
                self.topo["links"][0]["status"] = path.rsplit("/", 1)[1]
                self.ping["received"] = 0 if path.endswith("down") else 2
                self.ping["dropped"] = 2 - self.ping["received"]
                self.ping["dropped_percent"] = self.ping["dropped"] * 50
            if path.startswith("/host/"):
                self.topo["hosts"][0]["status"] = path.rsplit("/", 1)[1]
            return {"ok": True}

        for name, kwargs in (("control_get", {"side_effect": get}),
                             ("control_post", {"side_effect": post}),
                             ("analyze_with_llm", {"side_effect": self.main.LLMError("offline test")})):
            p = patch.object(self.main, name, **kwargs)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.client = TestClient(self.main.app)
        reg = self.client.post("/api/auth/register", json={"username": "testadmin", "password": "TestPass@123"})
        self.assertEqual(reg.status_code, 200, reg.text)

    def trigger(self, kind="link_down"):
        response = self.client.post("/api/faults/trigger", json={"type": kind, "src": "s1", "dst": "s2"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def analyze(self, event_id, **kwargs):
        response = self.client.post("/api/analyze", json={"event_id": event_id, **kwargs})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_original_analysis_survives_recovery(self):
        event_id = self.trigger()["event_id"]
        self.trigger("link_up")
        data = self.analyze(event_id)
        self.assertEqual(data["analysis"]["fault_type"], "link_down")
        self.assertEqual(data["snapshot"]["ping"]["received"], 0)
        detail = self.client.get(f"/api/history/{event_id}").json()
        self.assertEqual(detail["event"]["status"], "resolved")
        self.assertIsNotNone(detail["event"]["resolved_by"])

    def test_cross_user_cannot_access_other_users_analysis(self):
        event_id = self.trigger()["event_id"]
        analysis_id = self.analyze(event_id)["analysis_id"]
        other = TestClient(self.main.app)
        reg = other.post("/api/auth/register", json={"username": "otheruser", "password": "OtherPass@123"})
        self.assertEqual(reg.status_code, 200, reg.text)
        self.assertEqual(other.post("/api/analyze", json={"event_id": event_id}).status_code, 404)
        self.assertEqual(other.get(f"/api/history/{event_id}").status_code, 404)
        self.assertEqual(other.get(f"/api/history/{event_id}/export").status_code, 404)
        self.assertEqual(other.get(f"/api/analyses/{analysis_id}").status_code, 404)
        self.assertEqual(
            other.post(f"/api/analyses/{analysis_id}/feedback", json={"rating": "helpful", "comment": "x"}).status_code,
            404,
        )
        # Owner export works cleanly (regression check for missing user param).
        export = self.client.get(f"/api/history/{event_id}/export")
        self.assertEqual(export.status_code, 200, export.text)
        self.assertEqual(len(export.json()["analyses"]), 1)

    def test_recovery_response_includes_actual_state_and_new_ping(self):
        self.trigger()
        data = self.trigger("link_up")
        self.assertEqual(data["topology"]["links"][0]["status"], "up")
        self.assertEqual(data["ping"]["dropped_percent"], 0)
        self.assertEqual(data["status"], "restored")

    def test_recovery_without_observed_up_is_unconfirmed(self):
        event_id = self.trigger()["event_id"]
        self.control_post.side_effect = lambda *a, **kw: {"ok": True}
        result = self.trigger("link_up")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertTrue(result["warnings"])
        detail = self.client.get(f"/api/history/{event_id}").json()
        self.assertEqual(detail["event"]["status"], "active")

    def test_refresh_connectivity_is_read_only_and_not_historical(self):
        event_id = self.trigger()["event_id"]
        self.analyze(event_id)
        self.trigger("link_up")
        before = self.client.get("/api/history").json()["total"]
        data = self.client.get("/api/network/state").json()
        self.assertEqual(data["ping"]["received"], 2)
        self.assertEqual(data["topology"]["links"][0]["status"], "up")
        self.assertEqual(self.client.get("/api/history").json()["total"], before)

    def test_initial_history_load_does_not_wait_for_network_scan(self):
        self.trigger()
        self.control_get.reset_mock()
        self.control_get.side_effect = AssertionError("lightweight state must not call Mininet")
        response = self.client.get("/api/state?include_network=false")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["latest_event"])
        self.assertIsNone(response.json()["ping"])
        self.control_get.assert_not_called()

    def test_topology_poll_preserves_busy_indicator(self):
        self.control_get.return_value = {"topology": self.topo, "busy": True}
        self.control_get.side_effect = None
        self.assertTrue(self.client.get("/api/topology").json()["busy"])

    def test_busy_network_does_not_queue_scans_or_create_fault_records(self):
        with patch.object(self.main, "operation_lock") as lock:
            lock.acquire.return_value = False
            response = self.client.get("/api/network/state")
            self.assertEqual(response.status_code, 409)
            lock.acquire.assert_called_with(timeout=2)
            response = self.client.post("/api/faults/trigger", json={"type": "link_down", "src": "s1", "dst": "s2"})
            self.assertEqual(response.status_code, 409)
            lock.release.assert_not_called()
        self.control_get.assert_not_called()
        self.control_post.assert_not_called()
        self.assertEqual(self.client.get("/api/history").json()["total"], 0)

    def test_ping_failure_does_not_lose_completed_operation(self):
        original = self.control_get.side_effect
        self.control_get.side_effect = lambda path, **kw: (_ for _ in ()).throw(
            self.main.HTTPException(502, "timeout")) if path == "/snapshot" else original(path, **kw)
        data = self.trigger()
        self.assertFalse(data["ping"]["available"])
        self.assertTrue(data["warnings"])
        result = self.analyze(data["event_id"])
        self.assertEqual(result["analysis"]["fault_type"], "unknown")
        self.assertLessEqual(result["analysis"]["confidence"], 0.4)

    def test_action_timeout_is_saved_as_uncertain(self):
        self.control_post.side_effect = self.main.HTTPException(502, "action timeout")
        data = self.trigger()
        self.assertEqual(data["status"], "uncertain")
        self.assertFalse(data["control"]["ok"])
        detail = self.client.get(f"/api/history/{data['event_id']}").json()
        self.assertTrue(detail["initial_snapshot"])

    def test_control_error_body_reaches_saved_record_and_page_warning(self):
        event_id = self.trigger()["event_id"]
        for body, expected in ((json.dumps({"ok": False, "error": "OVS s1/s1-eth2: permission denied"}),
                                "OVS s1/s1-eth2: permission denied"),
                               ("upstream failed", "upstream failed"),
                               ("[]", "[]")):
            with self.subTest(body=body):
                response = self.main.requests.Response()
                response.status_code = 500
                response._content = body.encode("utf-8")
                response.encoding = "utf-8"
                with patch.object(self.main, "control_post", self.actual_control_post), patch.object(
                        self.main.requests, "post", return_value=response):
                    data = self.trigger("link_up")
                self.assertEqual(data["status"], "uncertain")
                self.assertIn("/link/up", data["control"]["error"])
                self.assertIn(expected, data["control"]["error"])
                self.assertIn(expected, " ".join(data["warnings"]))
                detail = self.client.get(f"/api/history/{data['event_id']}").json()
                self.assertIn(expected, json.dumps(detail, ensure_ascii=False))
        self.assertEqual(self.client.get(f"/api/history/{event_id}").json()["event"]["status"], "active")

    def test_control_validation_error_stays_4xx_without_creating_event(self):
        response = self.main.requests.Response()
        response.status_code = 400
        response._content = b'{"error": "link not found"}'
        with patch.object(self.main, "control_post", self.actual_control_post), patch.object(
                self.main.requests, "post", return_value=response):
            result = self.client.post("/api/faults/trigger", json={"type": "link_up", "src": "s1", "dst": "s2"})
        self.assertEqual(result.status_code, 400)
        self.assertIn("link not found", result.json()["detail"])
        self.assertEqual(self.client.get("/api/history").json()["total"], 0)

    def test_flow_send_without_reply_is_not_confirmed(self):
        with patch.object(self.main, "ryu_post", return_value={"ok": True, "dpid": 1, "xid": 7}), patch.object(
                self.main, "wait_flow_error", return_value=None):
            data = self.trigger("flow_error")
        self.assertEqual(data["status"], "unconfirmed")
        self.assertFalse(data["control"]["confirmed"])
        self.assertEqual(self.analyze(data["event_id"])["analysis"]["fault_type"], "unknown")

    def test_confirmed_flow_reply_is_available_in_original_snapshot(self):
        def inject(path, payload):
            with self.main.RYU_EVENTS_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"event": "ofp_error", "ts": self.main.now(),
                    "dpid": 1, "xid": 7, "type_name": "OFPET_BAD_MATCH", "code_name": "OFPBMC_BAD_PREREQ"}) + "\n")
            return {"ok": True, "dpid": 1, "xid": 7}
        with patch.object(self.main, "ryu_post", side_effect=inject):
            data = self.trigger("flow_error")
        self.assertTrue(data["control"]["confirmed"])
        result = self.analyze(data["event_id"])
        self.assertEqual(result["analysis"]["fault_type"], "flow_error")
        self.assertEqual(result["analysis"]["affected_devices"], ["s1"])

    def test_permanent_model_error_is_not_retried(self):
        with patch.object(self.main, "get_llm_config", return_value=("test-key", "https://test.invalid", "test-model", 1)), patch.object(
                self.main.requests, "post") as post:
            post.return_value.status_code = 401
            post.return_value.text = "Unauthorized"
            with self.assertRaises(self.main.LLMError):
                self.actual_llm({})
            self.assertEqual(post.call_count, 1)

    def test_history_versions_feedback_export_and_pagination(self):
        event_id = self.trigger()["event_id"]
        first = self.analyze(event_id)
        second = self.analyze(event_id)
        analysis_id = first["analysis_id"]
        feedback = self.client.post(f"/api/analyses/{analysis_id}/feedback", json={"rating": "helpful", "comment": "checked"})
        self.assertEqual(feedback.status_code, 200)
        old = self.client.get(f"/api/analyses/{analysis_id}").json()["analysis"]
        self.assertEqual(old["feedback"]["comment"], "checked")
        self.assertEqual(old["llm_error"], "offline test")
        self.assertEqual(old["mode"], "original")
        self.assertIn("need_more_info", old)
        data = self.client.get(f"/api/history/{event_id}/export").json()
        self.assertEqual(data["analysis"]["analysis_id"], second["analysis_id"])
        self.assertEqual(len(data["versions"]), 2)
        self.trigger("observe")
        page = self.client.get("/api/history?limit=1&offset=1").json()
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["items"][0]["id"], event_id)
        self.assertNotIn("initial_snapshot", page["items"][0])

    def test_legacy_event_does_not_silently_use_current_state(self):
        with self.main.db() as conn:
            conn.execute("INSERT INTO fault_events(type,created_at) VALUES('link_down','2026-01-01')")
        response = self.client.post("/api/analyze", json={"event_id": 1})
        self.assertEqual(response.status_code, 409)
        self.control_get.assert_not_called()

    def test_live_mode_collects_fresh_observations(self):
        event_id = self.trigger()["event_id"]
        self.trigger("link_up")
        result = self.analyze(event_id, mode="live")
        self.assertEqual(result["analysis"]["fault_type"], "normal")
        self.assertEqual(result["mode"], "live")

    def test_llm_request_receives_no_injection_labels(self):
        event_id = self.trigger()["event_id"]
        captured = {}
        def llm(data):
            captured["prompt"] = self.main.build_user_prompt(data)
            return self.main.offline_analysis(data)
        self.analyze_with_llm.side_effect = llm
        result = self.analyze(event_id)
        self.assertEqual(result["source"], "llm")
        self.assertNotIn('"event": {', captured["prompt"])
        self.assertNotIn('"type": "link_down"', captured["prompt"])
        self.assertNotIn("log_marker", captured["prompt"])

    def test_database_migration_is_idempotent(self):
        self.main.init_db()
        self.main.init_db()
        with self.main.db() as conn:
            names = {row["name"] for row in conn.execute("PRAGMA table_info(analyses)")}
        self.assertTrue({"need_more_info", "feedback", "mode", "llm_error"} <= names)

    def test_old_database_keeps_events_during_migration(self):
        old_path = Path(self.tmp.name) / "old.db"
        with closing(sqlite3.connect(old_path)) as conn, conn:
            conn.execute("CREATE TABLE fault_events(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, src TEXT, dst TEXT, status TEXT, created_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE analyses(id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, fault_type TEXT NOT NULL, confidence REAL NOT NULL, root_cause TEXT NOT NULL, evidence TEXT NOT NULL, suggestions TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("INSERT INTO fault_events(type,created_at) VALUES ('link_down','2026-01-01')")
        with patch.object(self.main, "DB_PATH", old_path):
            self.main.init_db()
            migrated_client = TestClient(self.main.app)
            reg = migrated_client.post("/api/auth/register", json={"username": "migrated", "password": "TestPass@123"})
            self.assertEqual(reg.status_code, 200, reg.text)
            detail = migrated_client.get("/api/history/1").json()
            self.assertEqual(detail["event"]["type"], "link_down")
            self.assertIsNone(detail["initial_snapshot"])

    def test_health_never_returns_api_key(self):
        with patch.dict(os.environ, {"LLM_API_KEY": "private-test-key"}), patch.object(
                self.main.requests, "get") as get:
            get.return_value.json.return_value = {"ok": True, "datapaths": [1]}
            response = self.client.get("/api/health/details")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("private-test-key", response.text)
        self.assertTrue(response.json()["services"]["llm"]["configured"])


if __name__ == "__main__":
    unittest.main()
