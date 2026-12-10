"""validate_analysis 的离线单测。

为了不依赖 FastAPI/uvicorn，测试直接从 backend/main.py 抽取纯函数执行。
后续如果校验逻辑拆成独立模块，可改成直接 import。

运行：python3 -m unittest discover -s tests
"""

import ast
import unittest
from pathlib import Path
from backend.diagnostics import command_risk

MAIN_PATH = Path(__file__).resolve().parent.parent / "backend" / "main.py"
WANTED_FUNCS = {"_require_text", "_require_text_list", "validate_analysis"}
WANTED_NAMES = {"FAULT_TYPES", "FAULT_TYPE_ALIASES", "RISK_LEVELS"}


def load_validation():
    tree = ast.parse(MAIN_PATH.read_text(encoding="utf-8"))
    body = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "LLMError":
            body.append(node)
        elif isinstance(node, ast.Assign):
            targets = {item.id for item in node.targets if isinstance(item, ast.Name)}
            if targets & WANTED_NAMES:
                body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in WANTED_FUNCS:
            body.append(node)

    namespace = {"command_risk": command_risk}
    exec(
        compile(ast.Module(body=body, type_ignores=[]), str(MAIN_PATH), "exec"),
        namespace,
    )
    return namespace["validate_analysis"], namespace["LLMError"]


class ValidateAnalysisTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validate, error = load_validation()
        cls.validate = staticmethod(validate)
        cls.LLMError = error

    def payload(self, **overrides):
        data = {
            "fault_type": "host_unreachable",
            "confidence": 0.8,
            "root_cause": "主机端口 down",
            "evidence": ["ping 失败"],
            "suggested_commands": [
                {"purpose": "验证", "command": "pingall", "risk": "low"}
            ],
            "verification": ["恢复后 pingall"],
            "need_more_info": [],
        }
        data.update(overrides)
        return data

    def test_normalizes_alias_spaces_and_percent(self):
        result = self.validate(self.payload(fault_type="HOST DOWN", confidence=85))
        self.assertEqual(result["fault_type"], "host_unreachable")
        self.assertEqual(result["confidence"], 0.85)

    def test_clamps_confidence(self):
        self.assertEqual(
            self.validate(self.payload(confidence=150))["confidence"], 1.0
        )
        self.assertEqual(
            self.validate(self.payload(confidence=-5))["confidence"], 0.0
        )
        self.assertEqual(
            self.validate(self.payload(confidence=0.3333))["confidence"], 0.333
        )

    def test_normalizes_command_risk(self):
        result = self.validate(
            self.payload(
                suggested_commands=[{"command": "ovs-vsctl show", "risk": "HIGH"}]
            )
        )
        command = result["suggested_commands"][0]
        self.assertEqual(command["risk"], "high")
        self.assertEqual(command["purpose"], "建议操作")

    def test_unknown_fault_type_rejected(self):
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(fault_type="banana"))

    def test_evidence_must_be_string_list(self):
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(evidence="not-a-list"))
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(evidence=["ok", 1]))

    def test_command_shape_rejected(self):
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(suggested_commands=[{"purpose": "x"}]))
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(suggested_commands=["pingall"]))

    def test_verification_must_be_string_list(self):
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(verification=[1]))

    def test_confidence_must_be_number(self):
        with self.assertRaises(self.LLMError):
            self.validate(self.payload(confidence="abc"))


if __name__ == "__main__":
    unittest.main()
