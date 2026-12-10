import copy
import unittest

from backend.diagnostics import correlated_events, model_evidence, offline_analysis, command_risk, constrain_analysis


def snapshot():
    return {
        "event": {"type": "link_down", "src": "s1", "metadata": {"control": "secret"}},
        "topology": {"switches": [{"name": "s1", "connected": True}, {"name": "s2", "connected": True}],
                     "hosts": [{"name": "h1", "status": "up", "injected_status": "down"}],
                     "links": [{"src": "s1", "dst": "s2", "status": "up", "injected_status": "down"}]},
        "ping": {"available": True, "complete": True, "received": 2, "total": 2},
        "structured_events": {"items": []}, "warnings": [],
    }


class DiagnosticsTest(unittest.TestCase):
    def test_injection_is_not_proof(self):
        self.assertEqual(offline_analysis(snapshot())["fault_type"], "normal")

    def test_missing_ping_is_never_healthy(self):
        data = snapshot()
        data["ping"] = {"available": False, "total": 0, "received": 0}
        self.assertEqual(offline_analysis(data)["fault_type"], "unknown")

    def test_partial_ping_is_never_healthy(self):
        data = snapshot()
        data["ping"]["complete"] = False
        result = offline_analysis(data)
        self.assertEqual(result["fault_type"], "unknown")
        self.assertLessEqual(result["confidence"], 0.4)

    def test_restore_with_failed_paths_not_healthy(self):
        data = snapshot()
        data["event"]["type"] = "link_up"
        data["ping"]["received"] = 0
        self.assertEqual(offline_analysis(data)["fault_type"], "unknown")

    def test_mixed_faults_report_both(self):
        data = snapshot()
        data["topology"]["hosts"][0]["status"] = "down"
        data["topology"]["links"][0]["status"] = "down"
        result = offline_analysis(data)
        self.assertEqual(result["fault_type"], "unknown")
        self.assertIn("h1", result["root_cause"])
        self.assertIn("s1-s2", result["root_cause"])

    def test_labels_removed_without_mutating_snapshot(self):
        original = snapshot()
        before = copy.deepcopy(original)
        data = model_evidence(original)
        self.assertNotIn("event", data)
        self.assertNotIn("injected_status", data["topology"]["links"][0])
        self.assertEqual(original, before)

    def test_flow_errors_correlate_dpid_xid_and_time(self):
        event = {"type": "flow_error", "metadata": {"started_at": "2026-11-02T12:00:00",
                 "control": {"dpid": 1, "xid": 7}}}
        records = [
            {"ts": "2026-11-02T11:59:59", "event": "ofp_error", "dpid": 1, "xid": 7},
            {"ts": "2026-11-02T12:00:01", "event": "ofp_error", "dpid": 2, "xid": 7},
            {"ts": "2026-11-02T12:00:01", "event": "ofp_error", "dpid": 1, "xid": 8},
            {"ts": "2026-11-02T12:00:01", "event": "flow_error_inject", "dpid": 1, "xid": 7},
            {"ts": "2026-11-02T12:00:01", "event": "ofp_error", "dpid": 1, "xid": 7},
        ]
        items = [{"line_no": n, "event": r} for n, r in enumerate(records, 1)]
        self.assertEqual([i["line_no"] for i in correlated_events(items, event)], [5])

    def test_risk_can_be_raised_but_never_lowered(self):
        self.assertEqual(command_risk("sudo ovs-ofctl del-flows s1", "low"), "high")
        self.assertEqual(command_risk("sudo ovs-ofctl mod-port s1 2 down", "low"), "medium")
        self.assertEqual(command_risk("sudo ovs-vsctl show", "high"), "high")

    def test_model_normal_contradicting_failed_ping_is_rejected(self):
        data = snapshot()
        result = offline_analysis(data)
        data["ping"]["received"] = 0
        result = constrain_analysis(result, data)
        self.assertEqual(result["fault_type"], "unknown")

    def test_normal_without_topology_is_rejected(self):
        data = snapshot()
        result = offline_analysis(data)
        data["topology"] = {}
        result = constrain_analysis(result, data)
        self.assertEqual(result["fault_type"], "unknown")
        self.assertTrue(result["need_more_info"])


if __name__ == "__main__":
    unittest.main()
