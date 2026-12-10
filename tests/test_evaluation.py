import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("evaluation", Path(__file__).resolve().parent.parent / "tools/eval_scenarios.py")
evaluation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluation)


class EvaluationTest(unittest.TestCase):
    def scenario(self):
        return {"name": "link", "expected": "link_down",
                "trigger": {"type": "link_down", "src": "s1", "dst": "s2"}}

    def test_fallback_is_not_llm_pass(self):
        with patch.object(evaluation, "post_json", side_effect=[{"event_id": 1}, {
                "source": "mock", "analysis": {"fault_type": "link_down", "affected_devices": ["s1", "s2"]}}]):
            result = evaluation.run_scenario(self.scenario(), "backend", "control", 0)
        self.assertEqual(result["status"], "fallback")
        self.assertTrue(result["pipeline_pass"])

    def test_model_type_and_device_metrics_are_independent(self):
        with patch.object(evaluation, "post_json", side_effect=[{"event_id": 1}, {
                "source": "llm", "analysis": {"fault_type": "link_down", "affected_devices": ["s3"]}}]):
            result = evaluation.run_scenario(self.scenario(), "backend", "control", 0)
        self.assertEqual(result["status"], "pass")
        self.assertFalse(result["device_match"])

    def test_all_cleanup_actions_attempted_after_one_fails(self):
        steps = [{"endpoint": "/host/up"}, {"endpoint": "/link/up"}]
        with patch.object(evaluation, "post_json", side_effect=[RuntimeError("failed"), {"ok": True}]) as post:
            with self.assertRaises(RuntimeError):
                evaluation.apply_steps("control", steps, best_effort=True)
        self.assertEqual(post.call_count, 2)

    def test_auto_topology_without_switch_links_is_supported(self):
        topology = {"switches": [{"name": "s1"}], "hosts": [{"name": "h1"}], "links": []}
        scenarios = evaluation.build_auto_scenarios(topology)
        evaluation.validate_scenarios(scenarios, topology)
        self.assertFalse(any(s["trigger"]["type"] == "link_down" for s in scenarios))


if __name__ == "__main__":
    unittest.main()
