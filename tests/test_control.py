"""Network-control regressions using detached fake Mininet objects."""

import ast
import copy
import ipaddress
import json
import re
import shlex
import subprocess
import time
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


def load_functions(filename, names, namespace=None):
    tree = ast.parse(Path(filename).read_text(encoding="utf-8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = namespace or {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), filename, "exec"), ns)
    return ns


ROOT = Path(__file__).resolve().parent.parent
VALIDATE = load_functions(str(ROOT / "mininet/topology_validation.py"), {"validate_spec"},
                          {"re": re, "ipaddress": ipaddress})["validate_spec"]
DEFAULT = json.loads((ROOT / "data/topology.json").read_text(encoding="utf-8"))
PORT_DUMPS = ["OFPST_PORT_DESC" + part for part in
              (ROOT / "tests/fixtures/ovs_2_17_ports.txt").read_text(encoding="utf-8").split("OFPST_PORT_DESC")[1:]]


class TopologyValidationTest(unittest.TestCase):
    def test_default_supported(self):
        VALIDATE(DEFAULT)

    def test_cycle_rejected_before_network_changes(self):
        spec = copy.deepcopy(DEFAULT)
        spec["links"].append({"src": "s1", "dst": "s3"})
        with self.assertRaises(ValueError):
            VALIDATE(spec)

    def test_self_link_duplicate_host_link_and_shell_names_rejected(self):
        for link in ({"src": "s1", "dst": "s1"}, {"src": "s2", "dst": "s1"},
                     {"src": "h1", "dst": "s2"}, {"src": "h1", "dst": "h2"}):
            spec = copy.deepcopy(DEFAULT)
            spec["links"].append(link)
            with self.subTest(link=link), self.assertRaises(ValueError):
                VALIDATE(spec)
        spec = copy.deepcopy(DEFAULT)
        spec["hosts"][0]["name"] = "h1;reboot"
        with self.assertRaises(ValueError):
            VALIDATE(spec)

    def test_same_ip_with_different_prefix_rejected(self):
        spec = copy.deepcopy(DEFAULT)
        spec["hosts"][1]["ip"] = "10.0.0.1/24"
        with self.assertRaises(ValueError):
            VALIDATE(spec)


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.ns = load_functions(str(ROOT / "mininet/control_service.py"),
            {"apply_spec", "add_host", "add_switch", "remove_host", "get_link_status", "parse_ovs_ports", "observed_ports", "link_key", "run_host_command", "set_linux_interface", "probe_pair", "ping_pairs", "topology_payload", "current_topology", "set_link_status", "set_ovs_ports"},
            {"copy": copy, "ipaddress": ipaddress, "re": re, "json": json, "subprocess": subprocess,
             "time": time, "shlex": shlex, "validate_spec": VALIDATE, "topology_spec": copy.deepcopy(DEFAULT),
             "host_states": {}, "link_states": {}, "save_spec": Mock(), "net": Mock(),
             "ThreadPoolExecutor": ThreadPoolExecutor, "wait": wait, "FIRST_COMPLETED": FIRST_COMPLETED,
             "net_lock": threading.Lock(), "topology_cache": None})

    def test_invalid_edit_never_changes_running_spec(self):
        before = copy.deepcopy(self.ns["topology_spec"])
        self.ns["apply_spec"] = Mock(side_effect=ValueError("start failed"))
        with self.assertRaises(ValueError):
            self.ns["add_switch"]({"name": "s4"})
        self.assertEqual(self.ns["topology_spec"], before)

    def test_failed_rebuild_restores_actual_previous_spec(self):
        before = copy.deepcopy(self.ns["topology_spec"])
        failed = Mock()
        failed.start.side_effect = RuntimeError("start failed")
        restored = Mock()
        factory = Mock(side_effect=[failed, restored])
        self.ns["make_net"] = factory
        with self.assertRaises(RuntimeError):
            self.ns["add_switch"]({"name": "s4"})
        self.assertEqual(factory.call_args_list[1].args[0], before)
        self.assertEqual(self.ns["topology_spec"], before)
        self.assertIs(self.ns["net"], restored)
        self.ns["save_spec"].assert_not_called()

    def test_outside_port_down_is_observed_without_injection(self):
        link = SimpleNamespace(intf1=SimpleNamespace(name="s1-eth2"), intf2=SimpleNamespace(name="s2-eth2"))
        ports = {"s1-eth2": {"config": "PORT_DOWN", "state": "0"},
                 "s2-eth2": {"config": "0", "state": "0"}}
        self.assertEqual(self.ns["get_link_status"](link, ports), "down")
        self.assertEqual(self.ns["get_link_status"](link, {}), "unknown")

    def test_real_ovs_output_parsing_and_controller_uuid(self):
        host = Mock(name="host")
        host.name = "h1"
        host.pid = 1001
        self.ns["net"] = SimpleNamespace(switches=[SimpleNamespace(name="s1", dpid="1")], hosts=[host])
        run = Mock(side_effect=[
            SimpleNamespace(stdout="OFPST_PORT_DESC reply (OF1.3):\n 1(s1-eth1): addr:00:00:00:00:00:01\n     config: PORT_DOWN\n     state: LINK_DOWN\n", returncode=0),
            SimpleNamespace(stdout="[11111111-2222-3333-4444-555555555555]", returncode=0),
            SimpleNamespace(stdout="true\n", returncode=0),
            SimpleNamespace(stdout='[{"ifname":"h1-eth0","flags":["BROADCAST","MULTICAST","UP","LOWER_UP"]}]', returncode=0),
        ])
        self.ns["subprocess"] = SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError)
        ports, switches, warnings = self.ns["observed_ports"]()
        self.assertEqual(ports["s1-eth1"]["config"], "PORT_DOWN")
        self.assertTrue(ports["h1-eth0"]["host_up"])
        self.assertTrue(switches[0]["connected"])
        self.assertEqual(warnings, [])

    def test_host_auto_address_does_not_collide(self):
        self.ns["apply_spec"] = Mock()
        self.ns["add_host"]({"name": "h4", "switch": "s1"})
        candidate = self.ns["apply_spec"].call_args.args[0]
        self.assertEqual(candidate["hosts"][-1]["ip"], "10.0.0.4/8")
        self.assertEqual(len(self.ns["topology_spec"]["hosts"]), 3)

    def test_user_ovs_output_does_not_copy_local_state_to_business_ports(self):
        self.ns["net"] = SimpleNamespace(
            switches=[SimpleNamespace(name=f"s{i}", dpid=str(i)) for i in range(1, 4)], hosts=[])
        replies = []
        for dump in PORT_DUMPS:
            replies.extend([SimpleNamespace(stdout=dump),
                            SimpleNamespace(stdout="[11111111-2222-3333-4444-555555555555]"),
                            SimpleNamespace(stdout="true", returncode=0)])
        self.ns["subprocess"] = SimpleNamespace(run=Mock(side_effect=replies),
                                               SubprocessError=subprocess.SubprocessError)
        ports, switches, warnings = self.ns["observed_ports"]()
        self.assertEqual(len(ports), 7)
        self.assertTrue(all(sw["connected"] for sw in switches))
        self.assertEqual(warnings, [])
        for name, flags in ports.items():
            with self.subTest(port=name):
                self.assertEqual(flags, {"config": "0", "state": "LIVE"})

    def test_local_up_does_not_hide_real_down_or_missing_port_state(self):
        for flags in ("config: PORT_DOWN\n     state: LINK_DOWN", "config: 0"):
            with self.subTest(flags=flags):
                dump = (f" 2(s1-eth2): addr:00:00:00:00:00:01\n     {flags}\n"
                        " LOCAL(s1): addr:00:00:00:00:00:02\n     config: 0\n     state: LIVE\n")
                self.ns["net"] = SimpleNamespace(switches=[SimpleNamespace(name="s1", dpid="1")], hosts=[])
                self.ns["subprocess"] = SimpleNamespace(run=Mock(side_effect=[
                    SimpleNamespace(stdout=dump), SimpleNamespace(stdout="[]")]),
                    SubprocessError=subprocess.SubprocessError)
                ports, _, _ = self.ns["observed_ports"]()
                expected = {"config": "PORT_DOWN", "state": "LINK_DOWN"} if "PORT_DOWN" in flags else {
                    "config": "0", "state": None}
                self.assertEqual(ports["s1-eth2"], expected)

    def test_real_port_parser_is_used_for_repeated_restore_and_topology(self):
        self.ns["run_host_command"] = Mock(return_value=SimpleNamespace(returncode=0))
        nodes = {f"s{i}": SimpleNamespace(name=f"s{i}", dpid=str(i),
                                        cmd=Mock(return_value="__NH_EXIT__0\n")) for i in range(1, 4)}
        links = [SimpleNamespace(intf1=SimpleNamespace(name=a, node=nodes[a.split("-")[0]]),
                                 intf2=SimpleNamespace(name=b, node=nodes[b.split("-")[0]]))
                 for a, b in (("s1-eth2", "s2-eth2"), ("s2-eth3", "s3-eth2"))]
        self.ns["net"] = SimpleNamespace(switches=list(nodes.values()), hosts=[], links=links)
        flags = {}

        def ovs(args, **kwargs):
            if args[0] == "ovs-vsctl":
                return SimpleNamespace(stdout="[11111111-2222-3333-4444-555555555555]"
                                       if args[-1] == "controller" else "true", returncode=0)
            if args[3] == "mod-port":
                flags[args[5]] = args[6]
                return SimpleNamespace(stdout="", returncode=0)
            self.assertEqual(args[3], "dump-ports-desc")
            dump = PORT_DUMPS[int(args[4][1:]) - 1]
            for name, status in flags.items():
                if status == "down":
                    dump = re.sub(r"(\d+\(" + re.escape(name) + r"\):[^\n]*\n)"
                                  r"     config:     0\n     state:      LIVE",
                                  r"\g<1>     config:     PORT_DOWN\n     state:      LINK_DOWN", dump)
            return SimpleNamespace(stdout=dump, returncode=0)

        self.ns["subprocess"] = SimpleNamespace(run=Mock(side_effect=ovs),
            SubprocessError=subprocess.SubprocessError, CalledProcessError=subprocess.CalledProcessError,
            TimeoutExpired=subprocess.TimeoutExpired)
        for _ in range(3):
            for link in links:
                src, dst = link.intf1.node.name, link.intf2.node.name
                self.assertEqual(self.ns["set_link_status"](src, dst, "down")["actual_status"], "down")
                self.assertEqual(self.ns["set_link_status"](src, dst, "up")["actual_status"], "up")
                # Repeated recovery is safe even when the link is already up.
                self.assertEqual(self.ns["set_link_status"](src, dst, "up")["actual_status"], "up")
                topo = self.ns["topology_payload"]()
                self.assertTrue(all(item["status"] == "up" for item in topo["links"]))
        self.ns["set_link_status"]("s1", "s2", "down")
        self.ns["set_link_status"]("s2", "s3", "down")
        self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual([item["status"] for item in self.ns["topology_payload"]()["links"]], ["up", "down"])

    def test_link_verification_skips_unrelated_devices_and_controllers(self):
        nodes = [SimpleNamespace(name=f"s{i}", dpid=str(i)) for i in range(1, 4)]
        link = SimpleNamespace(intf1=SimpleNamespace(name="s1-eth2", node=nodes[0]),
                               intf2=SimpleNamespace(name="s2-eth2", node=nodes[1]))
        host = SimpleNamespace(name="h1", cmd=Mock(side_effect=AssertionError("unrelated host")))
        self.ns["net"] = SimpleNamespace(switches=nodes, hosts=[host])
        run = Mock(side_effect=[SimpleNamespace(stdout=dump) for dump in PORT_DUMPS[:2]])
        self.ns["subprocess"] = SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError)
        self.ns["time"] = SimpleNamespace(monotonic=Mock(return_value=1))
        ports, _, warnings = self.ns["observed_ports"](link=link, deadline=1.5)
        self.assertEqual(self.ns["get_link_status"](link, ports), "up")
        self.assertEqual(warnings, [])
        self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["s1", "s2"])
        self.assertTrue(all(call.kwargs["timeout"] == 0.5 for call in run.call_args_list))
        host.cmd.assert_not_called()

    def test_ovs_command_failure_reports_endpoint_exit_code_and_stderr(self):
        src = SimpleNamespace(name="s1")
        dst = SimpleNamespace(name="s2")
        self.ns["net"] = SimpleNamespace(switches=[src, dst], links=[SimpleNamespace(
            intf1=SimpleNamespace(name="s1-eth2", node=src),
            intf2=SimpleNamespace(name="s2-eth2", node=dst))])
        failure = subprocess.CalledProcessError(1, "ovs-ofctl", stderr="permission denied")
        self.ns["subprocess"] = SimpleNamespace(run=Mock(side_effect=failure),
            CalledProcessError=subprocess.CalledProcessError, TimeoutExpired=subprocess.TimeoutExpired)
        with self.assertRaisesRegex(RuntimeError, "s1/s1-eth2.*退出码 1.*permission denied"):
            self.ns["set_ovs_ports"]("s1", "s2", "up")

    def test_ping_budget_reports_untested_paths(self):
        hosts = [SimpleNamespace(name="h1"), SimpleNamespace(name="h2")]
        self.ns["net"] = SimpleNamespace(hosts=hosts)
        clock = [0]
        self.ns["time"] = SimpleNamespace(monotonic=lambda: clock[0])
        def probe(src, dst, deadline):
            clock[0] = 20
            return {"src": src.name, "dst": dst.name, "ok": True}
        self.ns["probe_pair"] = probe
        result = self.ns["ping_pairs"](workers=1)
        self.assertFalse(result["complete"])
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["tested"], 1)
        self.assertEqual(result["untested"], 1)
        self.assertEqual(result["dropped"], 0)

    def test_one_hundred_percent_loss_is_not_success(self):
        hosts = [SimpleNamespace(name="h1", IP=lambda: "10.0.0.1"),
                 SimpleNamespace(name="h2", IP=lambda: "10.0.0.2")]
        self.ns["net"] = SimpleNamespace(hosts=hosts)
        self.ns["run_host_command"] = Mock(return_value=SimpleNamespace(
            returncode=1, stdout="100% packet loss", stderr=""))
        result = self.ns["ping_pairs"]()
        self.assertTrue(result["complete"])
        self.assertEqual(result["received"], 0)
        self.assertEqual(result["dropped_percent"], 100)

    def link_fixture(self):
        src, dst = SimpleNamespace(name="s1", cmd=Mock(return_value="__NH_EXIT__0")), SimpleNamespace(name="s2", cmd=Mock(return_value="__NH_EXIT__0"))
        link = SimpleNamespace(intf1=SimpleNamespace(name="s1-eth2", node=src),
                               intf2=SimpleNamespace(name="s2-eth1", node=dst))
        self.ns["net"] = SimpleNamespace(links=[link], switches=[src, dst])
        self.ns["set_ovs_ports"] = Mock()
        self.ns["run_host_command"] = Mock(return_value=SimpleNamespace(returncode=0))
        ports = {"s1-eth2": {"config": "0", "state": "0"}, "s2-eth1": {"config": "0", "state": "0"}}
        self.ns["observed_ports"] = Mock(return_value=(ports, [], []))
        return src, dst, ports

    def test_restore_sets_both_linux_interfaces_and_openflow_ports(self):
        src, dst, ports = self.link_fixture()
        result = self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual(result, {"verified": True, "actual_status": "up"})
        commands = self.ns["run_host_command"].call_args_list
        self.assertEqual(commands[0].args, (src, ["ip", "link", "set", "dev", "s1-eth2", "up"], 5))
        self.assertEqual(commands[1].args, (dst, ["ip", "link", "set", "dev", "s2-eth1", "up"], 5))
        src.cmd.assert_not_called()
        dst.cmd.assert_not_called()
        self.ns["set_ovs_ports"].assert_called_once_with("s1", "s2", "up")
        self.assertEqual(self.ns["link_states"][("s1", "s2")], "up")

    def test_restore_command_failure_never_marked_success(self):
        src, _, _ = self.link_fixture()
        self.ns["run_host_command"].return_value = SimpleNamespace(
            returncode=1, stderr="Operation not permitted", stdout="")
        with self.assertRaisesRegex(RuntimeError, "s1-eth2.*退出码 1.*Operation not permitted"):
            self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual(self.ns["link_states"], {})

    def test_interface_timeout_releases_operation_with_clear_error(self):
        self.link_fixture()
        self.ns["run_host_command"].side_effect = subprocess.TimeoutExpired("ip link", 5)
        with self.assertRaisesRegex(RuntimeError, "Linux 接口 s1-eth2.*timed out"):
            self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual(self.ns["link_states"], {})

    def test_missing_observation_reports_unknown_and_both_endpoints(self):
        self.link_fixture()
        self.ns["observed_ports"].return_value = ({}, [], ["OVS query timed out"])
        self.ns["time"] = SimpleNamespace(monotonic=Mock(side_effect=[0, 4]), sleep=Mock())
        with self.assertRaisesRegex(RuntimeError, "状态采集不完整.*s1-eth2.*s2-eth1.*OVS query timed out"):
            self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual(self.ns["link_states"], {})

    def test_restore_still_down_after_deadline_is_failure(self):
        _, _, ports = self.link_fixture()
        ports["s1-eth2"]["state"]="LINK_DOWN"
        self.ns["time"] = SimpleNamespace(monotonic=Mock(side_effect=[0, 4]), sleep=Mock())
        with self.assertRaises(RuntimeError):
            self.ns["set_link_status"]("s1", "s2", "up")
        self.assertEqual(self.ns["link_states"], {})

    def test_restore_waits_for_observed_port_transition(self):
        _, _, up = self.link_fixture()
        down=copy.deepcopy(up);down["s1-eth2"]["state"]="LINK_DOWN"
        self.ns["observed_ports"].side_effect=[(down, [], []), (up, [], [])]
        self.ns["time"] = SimpleNamespace(monotonic=Mock(return_value=0), sleep=Mock())
        self.assertTrue(self.ns["set_link_status"]("s1", "s2", "up")["verified"])
        self.ns["time"].sleep.assert_called_once()

    def test_ping_retries_transient_failure_and_preserves_evidence(self):
        first=Mock(side_effect=[SimpleNamespace(returncode=1, stdout="100% packet loss", stderr=""),
                               SimpleNamespace(returncode=0, stdout="0% packet loss", stderr="")])
        hosts=[SimpleNamespace(name="h1", IP=lambda:"10.0.0.1"),
               SimpleNamespace(name="h2", IP=lambda:"10.0.0.2")]
        self.ns["net"]=SimpleNamespace(hosts=hosts)
        self.ns["run_host_command"] = lambda host, *args: first() if host.name == "h1" else SimpleNamespace(
            returncode=0, stdout="0% packet loss", stderr="")
        result=self.ns["ping_pairs"]()
        self.assertEqual(result["received"],2)
        self.assertTrue(result["results"][0]["recovered_on_retry"])
        self.assertEqual(result["results"][0]["initial_output"],"100% packet loss")

    def test_failed_paths_run_in_parallel_without_mininet_shells(self):
        barrier = threading.Barrier(6)
        hosts = [SimpleNamespace(name=f"h{i}", IP=lambda i=i: f"10.0.0.{i}",
                                 cmd=Mock(side_effect=AssertionError("shared shell must not be used")))
                 for i in range(1, 4)]
        def probe(host, command, timeout):
            barrier.wait(timeout=2)
            return SimpleNamespace(returncode=1, stdout="100% packet loss", stderr="")
        self.ns["net"] = SimpleNamespace(hosts=hosts)
        self.ns["run_host_command"] = probe
        result = self.ns["ping_pairs"]()
        self.assertTrue(result["complete"])
        self.assertEqual(result["tested"], 6)
        self.assertEqual(result["dropped_percent"], 100)
        for host in hosts:
            host.cmd.assert_not_called()

    def test_namespace_probe_errors_are_missing_evidence_not_packet_loss(self):
        self.ns["net"] = SimpleNamespace(hosts=[
            SimpleNamespace(name="h1", IP=lambda: "10.0.0.1"),
            SimpleNamespace(name="h2", IP=lambda: "10.0.0.2")])
        self.ns["run_host_command"] = Mock(side_effect=subprocess.TimeoutExpired("nsenter", 1))
        result = self.ns["ping_pairs"]()
        self.assertFalse(result["complete"])
        self.assertEqual(result["errors"], 2)
        self.assertEqual(result["dropped"], 0)
        self.assertIsNone(result["dropped_percent"])

    def test_host_command_uses_bounded_independent_namespace_process(self):
        run = Mock(return_value=SimpleNamespace(returncode=0))
        self.ns["subprocess"] = SimpleNamespace(run=run)
        self.ns["run_host_command"](SimpleNamespace(pid=1234), ["ping", "10.0.0.2"], 1.5)
        self.assertEqual(run.call_args.args[0],
                         ["nsenter", "--target", "1234", "--net", "--", "ping", "10.0.0.2"])
        self.assertEqual(run.call_args.kwargs["timeout"], 1.5)

    def test_topology_poll_returns_immediately_while_scan_holds_network_lock(self):
        self.ns["topology_payload"] = Mock(side_effect=AssertionError("must not collect while busy"))
        self.ns["topology_cache"] = (time.monotonic(), {"available": True, "links": []})
        with self.ns["net_lock"]:
            result = self.ns["current_topology"]()
        self.assertTrue(result["busy"])
        self.assertTrue(result["cached"])
        self.assertTrue(result["topology"]["available"])
        self.ns["topology_payload"].assert_not_called()

    def test_topology_poll_cache_is_detached_and_expires(self):
        self.ns["topology_cache"] = (0, {"links": [{"status": "up"}]})
        self.ns["time"] = SimpleNamespace(monotonic=Mock(return_value=1))
        collect = self.ns["topology_payload"] = Mock(return_value={"links": []})
        result = self.ns["current_topology"]()
        result["topology"]["links"][0]["status"] = "down"
        self.assertEqual(self.ns["topology_cache"][1]["links"][0]["status"], "up")
        collect.assert_not_called()
        self.ns["time"].monotonic.return_value = 3
        self.assertEqual(self.ns["current_topology"]()["topology"], {"links": []})
        collect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
