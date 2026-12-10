import copy
import json
import re
import ipaddress
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from functools import partial
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from mininet.net import Mininet
from mininet.node import OVSKernelSwitch, RemoteController
from topo import DEFAULT_TOPOLOGY, build_topo
from topology_validation import validate_spec

HOST = "127.0.0.1"
PORT = 9000

net = None
net_lock = threading.Lock()
link_states = {}
host_states = {}
topology_cache = None
topology_spec = copy.deepcopy(DEFAULT_TOPOLOGY)
TOPOLOGY_FILE = Path(__file__).resolve().parent.parent / "data" / "topology.json"


def json_response(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    return json.loads(raw.decode("utf-8"))


def load_saved_spec():
    if TOPOLOGY_FILE.exists():
        try:
            spec = json.loads(TOPOLOGY_FILE.read_text(encoding="utf-8"))
            validate_spec(spec)
            print(f"[control] loaded topology from {TOPOLOGY_FILE}")
            return spec
        except Exception as exc:
            print(f"[control] failed to load {TOPOLOGY_FILE}: {exc}; using default")
    return copy.deepcopy(DEFAULT_TOPOLOGY)


def save_spec(spec):
    try:
        TOPOLOGY_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOPOLOGY_FILE.write_text(
            json.dumps(spec, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"[control] saved topology to {TOPOLOGY_FILE}")
    except Exception as exc:
        print(f"[control] failed to save topology: {exc}")


def make_net(spec):
    return Mininet(
        topo=build_topo(spec),
        controller=partial(RemoteController, ip="127.0.0.1", port=6653),
        switch=partial(OVSKernelSwitch, protocols="OpenFlow13"),
        autoSetMacs=True,
    )


def _apply_with_retry(func, *args, attempts=3, delay=0.5):
    """重建后网卡和 OVS 端口可能还没就绪，失败时短暂重试。"""
    last_exc = None
    for _ in range(attempts):
        try:
            func(*args)
            return None
        except Exception as exc:
            last_exc = exc
            time.sleep(delay)
    return last_exc


def replay_faults(saved_hosts, saved_links):
    """按重建前记录的故障清单，在新拓扑上重放仍然适用的故障。

    只重放状态为 down 的条目。端点被删除或改名时跳过并返回警告，
    不影响重建本身完成。调用方必须持有 net_lock，且新网络已经启动。
    """
    warnings = []
    if net is None:
        return ["网络未启动，跳过故障重放"]

    host_names = {host.name for host in net.hosts}
    switch_names = {switch.name for switch in net.switches}
    applied = 0

    # 先重放主机不可达：它会把主机网卡和接入链路一起置为 down
    for name, status in saved_hosts.items():
        if status != "down":
            continue
        if name not in host_names:
            warnings.append(f"主机 {name} 已不存在，跳过")
            continue
        exc = _apply_with_retry(set_host_status, name, "down")
        if exc is not None:
            warnings.append(f"主机 {name} 重放失败：{exc}")
        else:
            applied += 1

    # 再重放交换机之间的链路；主机链路已由上面的主机故障处理
    for link, status in saved_links.items():
        if status != "down":
            continue
        if not isinstance(link, tuple) or len(link) != 2:
            warnings.append(f"无法识别的链路键 {link!r}，跳过")
            continue
        src, dst = link
        if src in host_names or dst in host_names:
            continue
        if src not in switch_names or dst not in switch_names:
            warnings.append(f"链路 {src}-{dst} 的端点已不存在，跳过")
            continue
        exc = _apply_with_retry(set_link_status, src, dst, "down")
        if exc is not None:
            warnings.append(f"链路 {src}-{dst} 重放失败：{exc}")
        else:
            applied += 1

    print(f"[control] 故障重放完成：成功 {applied} 项，警告 {len(warnings)} 条")
    return warnings


def apply_spec(spec):
    """停止旧网络并按新 spec 重建。调用方必须持有 net_lock。"""
    global net, topology_spec, topology_cache
    topology_cache = None

    spec = copy.deepcopy(spec)
    validate_spec(spec)
    previous = copy.deepcopy(topology_spec)
    # 重建会重新创建所有链路和主机，故障状态先备份，重建完成后再重放
    saved_host_states = copy.deepcopy(host_states)
    saved_link_states = copy.deepcopy(link_states)
    host_states.clear()
    link_states.clear()

    if net is not None:
        try:
            net.stop()
        except Exception:
            pass

    try:
        net = make_net(spec)
        net.start()
    except Exception:
        # 新拓扑启动失败时，尽量恢复旧拓扑
        try:
            net.stop()
        except Exception:
            pass
        try:
            net = make_net(previous)
            net.start()
        except Exception:
            pass
        raise

    topology_spec = copy.deepcopy(spec)
    save_spec(topology_spec)

    # 新拓扑已就绪，把重建前仍然适用的故障重新施加回去
    for warning in replay_faults(saved_host_states, saved_link_states):
        print(f"[control] 故障重放：{warning}")


def link_key(src, dst):
    return tuple(sorted((src, dst)))


def parse_ovs_ports(output):
    """Keep each OpenFlow port block separate, including the LOCAL boundary."""
    ports, current = {}, None
    for line in output.splitlines():
        match = re.match(r"\s*([^\s(]+)\(([^)]+)\):", line)
        if match:
            # LOCAL is a bridge's internal port, not a Mininet link endpoint.
            # Reset even for an unrecognised port ID so its flags cannot leak.
            current = match.group(2) if match.group(1).isdigit() else None
            if current:
                ports[current] = {"config": None, "state": None}
            continue
        if current:
            for field in ("config", "state"):
                if line.strip().startswith(field + ":"):
                    ports[current][field] = line.split(":", 1)[1].strip()
    return ports


def run_host_command(host, command, timeout):
    """Use a separate, bounded process; never share a Mininet host's shell."""
    return subprocess.run(["nsenter", "--target", str(host.pid), "--net", "--", *command],
                          capture_output=True, text=True, timeout=timeout)


def set_linux_interface(interface, status):
    try:
        result = run_host_command(interface.node, ["ip", "link", "set", "dev", interface.name, status], 5)
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(f"Linux 接口 {interface.name} 设置 {status} 失败：{exc}") from exc
    if result.returncode:
        raise RuntimeError(f"Linux 接口 {interface.name} 设置 {status} 失败"
                           f"（退出码 {result.returncode}）：{result.stderr or result.stdout}")


def observed_ports(link=None, deadline=None):
    """Read OVS OpenFlow config/state flags and host interface flags."""
    ports, warnings, switches = {}, [], []
    if deadline is None:
        deadline = time.monotonic() + 10
    target_nodes = {link.intf1.node.name, link.intf2.node.name} if link else None
    for sw in net.switches:
        if target_nodes is not None and sw.name not in target_nodes:
            continue
        connected = None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            warnings.append(f"交换机 {sw.name} 未检测：状态采集达到时间上限")
            switches.append({"name": sw.name, "dpid": str(sw.dpid), "connected": None})
            continue
        try:
            result = subprocess.run(
                ["ovs-ofctl", "-O", "OpenFlow13", "dump-ports-desc", sw.name],
                check=True, capture_output=True, text=True, timeout=min(2, remaining))
            ports.update(parse_ovs_ports(result.stdout))
            # Link verification needs port flags, not a full controller survey.
            if target_nodes is not None:
                switches.append({"name": sw.name, "dpid": str(sw.dpid), "connected": None})
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("controller status", 10)
            controller_ids = subprocess.run(["ovs-vsctl", "get", "Bridge", sw.name, "controller"],
                                            check=True, capture_output=True, text=True, timeout=min(2, remaining))
            identifiers = re.findall(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", controller_ids.stdout)
            if not identifiers:
                raise ValueError("交换机未配置控制器")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired("controller status", 10)
            value = subprocess.run(["ovs-vsctl", "get", "Controller", identifiers[0], "is_connected"],
                                   capture_output=True, text=True, timeout=min(2, remaining))
            if value.returncode == 0:
                connected = value.stdout.strip() == "true"
            else:
                warnings.append(f"无法读取 {sw.name} 的控制器连接状态")
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            warnings.append(f"交换机 {sw.name} 状态采集失败：{exc}")
        switches.append({"name": sw.name, "dpid": str(sw.dpid), "connected": connected})
    for host in net.hosts:
        if target_nodes is not None and host.name not in target_nodes:
            continue
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                warnings.append(f"主机 {host.name} 未检测：状态采集达到时间上限")
                continue
            result = run_host_command(host, ["ip", "-j", "link", "show"], min(2, remaining))
            if result.returncode:
                raise ValueError(result.stderr or "ip link show failed")
            for interface in json.loads(result.stdout):
                ports[interface["ifname"]] = {
                    "host_up": "UP" in interface.get("flags", [])}
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f"主机 {host.name} 状态采集失败：{exc}")
    return ports, switches, warnings


def get_link_status(link, ports):
    states = []
    for interface in (link.intf1, link.intf2):
        observed = ports.get(interface.name, {})
        if "host_up" in observed:
            states.append("up" if observed["host_up"] else "down")
        elif observed.get("config") is not None and observed.get("state") is not None:
            flags = observed["config"] + " " + observed["state"]
            states.append("down" if "PORT_DOWN" in flags or "LINK_DOWN" in flags else "up")
        else:
            states.append("unknown")
    return "down" if "down" in states else "up" if states == ["up", "up"] else "unknown"


def topology_payload():
    global topology_cache
    ports, switches, warnings = observed_ports()
    links = []
    for link in net.links:
        status = get_link_status(link, ports)
        if status == "unknown":
            warnings.append(f"链路 {link.intf1.name}-{link.intf2.name} 状态未能完整采集")
        links.append(
            {
                "src": link.intf1.node.name,
                "dst": link.intf2.node.name,
                "src_intf": link.intf1.name,
                "dst_intf": link.intf2.name,
                "status": status,
                "injected_status": link_states.get(link_key(link.intf1.node.name, link.intf2.node.name)),
                "src_observed": ports.get(link.intf1.name),
                "dst_observed": ports.get(link.intf2.name),
            }
        )

    hosts = []
    for host in net.hosts:
        attachments = [l["status"] for l in links if host.name in (l["src"], l["dst"])]
        status = "up" if "up" in attachments else "down" if attachments and all(s == "down" for s in attachments) else "unknown"
        # 主机失去接入链路时 defaultIntf() 为 None，直接取 IP 会抛 AttributeError
        try:
            host_ip = host.IP()
        except AttributeError:
            host_ip = None
        hosts.append({"name": host.name, "ip": host_ip, "pid": host.pid, "status": status,
                      "injected_status": host_states.get(host.name)})
    payload = {"available": True, "switches": switches, "hosts": hosts, "links": links,
               "warnings": warnings, "status_source": "ovs_ports_and_host_interfaces"}
    topology_cache = (time.monotonic(), copy.deepcopy(payload))
    return payload


def current_topology():
    # Polls must not queue behind a connectivity scan and exhaust HTTP workers.
    if not net_lock.acquire(blocking=False):
        cached = topology_cache
        return {"ok": True, "busy": True, "cached": cached is not None,
                "topology": copy.deepcopy(cached[1]) if cached else {"available": False}}
    try:
        cached = topology_cache
        payload = (copy.deepcopy(cached[1]) if cached and time.monotonic() - cached[0] < 2
                   else topology_payload())
        return {"ok": True, "busy": False, "topology": payload}
    finally:
        net_lock.release()


def set_ovs_ports(src, dst, status):
    switch_names = {sw.name for sw in net.switches}

    for link in net.links:
        names = {link.intf1.node.name, link.intf2.node.name}
        if names != {src, dst}:
            continue

        for intf in (link.intf1, link.intf2):
            if intf.node.name not in switch_names:
                continue

            try:
                subprocess.run(
                    ["ovs-ofctl", "-O", "OpenFlow13", "mod-port",
                     intf.node.name, intf.name, status],
                    check=True, capture_output=True, timeout=5, text=True)
            except subprocess.CalledProcessError as exc:
                detail = (exc.stderr or exc.stdout or str(exc)).strip()
                raise RuntimeError(
                    f"OVS 端口 {intf.node.name}/{intf.name} 设置 {status} 失败"
                    f"（退出码 {exc.returncode}）：{detail}") from exc
            except (subprocess.TimeoutExpired, OSError) as exc:
                raise RuntimeError(
                    f"OVS 端口 {intf.node.name}/{intf.name} 设置 {status} 失败：{exc}") from exc
        return

    raise RuntimeError(f"链路不存在：{src}-{dst}")


def set_link_status(src, dst, status):
    global topology_cache
    topology_cache = None
    if status not in ("up", "down"):
        raise ValueError("status must be up or down")
    targets = [link for link in net.links if
               {link.intf1.node.name, link.intf2.node.name} == {src, dst}]
    if len(targets) != 1:
        raise ValueError(f"expected one link: {src}-{dst}")
    link = targets[0]
    if status == "down":
        set_ovs_ports(src, dst, "down")
    # Restore both Linux interfaces as well as OpenFlow PORT_DOWN. Check command
    # failures instead of relying on configLinkStatus's unverified shell output.
    for interface in (link.intf1, link.intf2):
        set_linux_interface(interface, status)
    if status == "up":
        set_ovs_ports(src, dst, "up")
    deadline = time.monotonic() + 3
    while True:
        ports, _, warnings = observed_ports(link=link, deadline=deadline)
        actual = get_link_status(link, ports)
        if actual == status:
            break
        if time.monotonic() >= deadline:
            details = "; ".join(f"{intf.name}: {ports.get(intf.name, '未采集到')}"
                                for intf in (link.intf1, link.intf2))
            reason = "状态采集不完整，无法确认" if actual == "unknown" else "实际状态未达到请求值"
            raise RuntimeError(f"链路 {src}-{dst} 请求 {status}，{reason}（{actual}）；"
                               f"{details}；{'；'.join(warnings)}")
        time.sleep(0.1)
    link_states[link_key(src, dst)] = status
    return {"verified": True, "actual_status": actual}


def set_host_status(host_name, status):
    """把主机接入链路和主机网卡一起置为 up/down。"""
    global topology_cache
    topology_cache = None
    if status not in ("down", "up"):
        raise ValueError("status must be down or up")
    if not isinstance(host_name, str) or not host_name:
        raise ValueError("主机名称不能为空")

    host = next((item for item in net.hosts if item.name == host_name), None)
    if host is None:
        raise ValueError(f"主机不存在：{host_name}")

    switch_names = {sw.name for sw in net.switches}
    targets = []
    for link in net.links:
        if link.intf1.node.name == host_name:
            host_intf, other = link.intf1, link.intf2
        elif link.intf2.node.name == host_name:
            host_intf, other = link.intf2, link.intf1
        else:
            continue

        if other.node.name not in switch_names:
            continue
        targets.append((host_intf, other))

    if not targets:
        raise ValueError(f"host has no switch link: {host_name}")

    for host_intf, switch_intf in targets:
        if status == "down":
            subprocess.run(
                [
                    "ovs-ofctl",
                    "-O",
                    "OpenFlow13",
                    "mod-port",
                    switch_intf.node.name,
                    switch_intf.name,
                    "down",
                ],
                check=True,
                capture_output=True,
                timeout=5,
                text=True,
            )
            set_linux_interface(host_intf, "down")
        else:
            set_linux_interface(host_intf, "up")
            subprocess.run(
                [
                    "ovs-ofctl",
                    "-O",
                    "OpenFlow13",
                    "mod-port",
                    switch_intf.node.name,
                    switch_intf.name,
                    "up",
                ],
                check=True,
                capture_output=True,
                timeout=5,
                text=True,
            )

        link_states[link_key(host_name, switch_intf.node.name)] = status

    host_states[host_name] = status
    print(f"[control] host {host_name} -> {status}")


def probe_pair(src, dst, deadline):
    outputs = []
    ok = False
    for _ in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            result = run_host_command(src, ["env", "LC_ALL=C", "ping", "-n", "-c", "1",
                                           "-W", "1", "-w", "2", dst.IP()], min(2.5, remaining))
            output = result.stdout + (result.stderr or "")
            ok = result.returncode == 0
            # ping returns 1 for no replies; errors in nsenter/the command are
            # missing evidence, not proof of packet loss.
            error = result.returncode not in (0, 1) or output.lstrip().startswith("nsenter:")
        except (subprocess.SubprocessError, OSError) as exc:
            output, error = str(exc), True
        outputs.append(output)
        if ok or error:
            return {"src": src.name, "dst": dst.name, "ok": ok, "output": output,
                    "initial_output": outputs[0], "recovered_on_retry": ok and len(outputs) > 1,
                    "error": output if error else None}
    if not outputs:
        return None
    return {"src": src.name, "dst": dst.name, "ok": False, "output": outputs[-1],
            "initial_output": outputs[0], "recovered_on_retry": False, "error": None}


def ping_pairs(budget=6, workers=8):
    """Probe independent namespaces concurrently within one collection budget."""
    started = time.monotonic()
    deadline = started + budget
    pairs = iter((src, dst) for src in net.hosts for dst in net.hosts if src.name != dst.name)
    results, pending = [], set()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        exhausted = False
        while True:
            while not exhausted and len(pending) < workers and time.monotonic() < deadline:
                pair = next(pairs, None)
                if pair is None:
                    exhausted = True
                    break
                pending.add(pool.submit(probe_pair, *pair, deadline))
            if not pending:
                break
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                item = future.result()
                if item is not None:
                    results.append(item)

    results.sort(key=lambda item: (item["src"], item["dst"]))
    total = len(net.hosts) * (len(net.hosts) - 1)
    attempted = len(results)
    errors = sum(1 for item in results if item.get("error"))
    received = sum(1 for item in results if item["ok"])
    measured = attempted - errors
    dropped = measured - received
    dropped_percent = round(dropped * 100.0 / measured, 2) if measured else None

    return {
        "available": True,
        "complete": measured == total,
        "tested": measured,
        "attempted": attempted,
        "untested": total - measured,
        "errors": errors,
        "results": results,
        "total": total,
        "received": received,
        "dropped": dropped,
        "dropped_percent": dropped_percent,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


class ControlHandler(BaseHTTPRequestHandler):
    server_version = "NetHelperControl/0.2"

    def log_message(self, fmt, *args):
        print("[control] " + (fmt % args))

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/health":
                json_response(self, 200, {"ok": net is not None, "service": "nethelper-control"})
                return

            if path == "/topology":
                json_response(self, 200, current_topology())
                return

            if path == "/snapshot":
                with net_lock:
                    topology = topology_payload()
                    ping = ping_pairs()
                warnings = list(topology.get("warnings", []))
                if ping["attempted"] < ping["total"]:
                    warnings.append("连通性检测达到时间上限，部分通路未检测")
                if ping["errors"]:
                    warnings.append(f"{ping['errors']} 条连通性探测执行失败，结果不计为丢包，请检查探测错误")
                json_response(self, 200, {"ok": True, "ping": ping,
                                         "topology": topology, "warnings": warnings})
                return

            if path == "/topology/spec":
                with net_lock:
                    json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/pingall":
                with net_lock:
                    result = ping_pairs()
                json_response(self, 200, {"ok": True, **result})
                return

            if path == "/ping":
                query = parse_qs(urlparse(self.path).query)
                src_name = (query.get("src") or [""])[0]
                dst_name = (query.get("dst") or [""])[0]
                with net_lock:
                    src = net.get(src_name)
                    dst = net.get(dst_name)
                    if src is None or dst is None or src_name == dst_name:
                        json_response(self, 400, {"ok": False, "error": "请选择两台不同的主机"})
                        return
                    result = probe_pair(src, dst, time.monotonic() + 6)
                json_response(self, 200, {"ok": True, "result": result})
                return

            if path == "/debug/h1":
                with net_lock:
                    output = net.get("h1").cmd(
                        "ip addr; echo '---ROUTE---'; ip route; "
                        "echo '---NEIGH---'; ip neigh; "
                        "echo '---PING---'; ping -c 1 -W 1 10.0.0.2"
                    )
                json_response(self, 200, {"ok": True, "output": output})
                return

            json_response(self, 404, {"ok": False, "error": "not found"})
        except Exception as exc:
            json_response(self, 500, {"ok": False, "error": str(exc)})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            try:
                data = read_json(self)
            except Exception as exc:
                json_response(self, 400, {"ok": False, "error": f"invalid JSON: {exc}"})
                return
            if not isinstance(data, dict):
                json_response(self, 400, {"ok": False, "error": "JSON body must be an object"})
                return

            if path in ("/link/down", "/link/up"):
                src = data.get("src")
                dst = data.get("dst")
                if not isinstance(src, str) or not isinstance(dst, str) or not src or not dst:
                    json_response(self, 400, {"ok": False, "error": "源和目标不能为空"})
                    return

                status = "down" if path.endswith("down") else "up"
                with net_lock:
                    verification = set_link_status(src, dst, status)

                json_response(self, 200, {"ok": True, "src": src, "dst": dst, "status": status, **verification})
                return

            if path in ("/host/down", "/host/up"):
                host = data.get("host") or data.get("name")
                if not isinstance(host, str) or not host:
                    json_response(self, 400, {"ok": False, "error": "主机名称不能为空"})
                    return

                status = "down" if path.endswith("down") else "up"
                with net_lock:
                    set_host_status(host, status)

                json_response(self, 200, {"ok": True, "host": host, "status": status})
                return

            if path == "/topology/rebuild":
                with net_lock:
                    apply_spec(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/host/add":
                with net_lock:
                    add_host(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/host/remove":
                with net_lock:
                    remove_host(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/host/update":
                with net_lock:
                    update_host(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/switch/add":
                with net_lock:
                    add_switch(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/switch/remove":
                with net_lock:
                    remove_switch(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/link/add":
                with net_lock:
                    add_link(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            if path == "/link/remove":
                with net_lock:
                    remove_link(data)
                json_response(self, 200, {"ok": True, "spec": copy.deepcopy(topology_spec)})
                return

            json_response(self, 404, {"ok": False, "error": "not found"})
        except ValueError as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            json_response(self, 500, {"ok": False, "error": str(exc)})


def add_host(data):
    candidate = copy.deepcopy(topology_spec)
    name = data.get("name")
    ip = data.get("ip")
    switch = data.get("switch")

    if not name or not switch:
        raise ValueError("主机名称和接入交换机不能为空")

    names = {sw.get("name") for sw in candidate["switches"]} | {h["name"] for h in candidate["hosts"]}
    if name in names:
        raise ValueError(f"名称已存在：{name}，交换机和主机不能重名")

    if switch not in {sw.get("name") for sw in candidate["switches"]}:
        raise ValueError(f"交换机不存在：{switch}")

    if ip and any(h["ip"] == ip for h in candidate["hosts"]):
        raise ValueError(f"IP 已被占用：{ip}")

    candidate["hosts"].append({"name": name, "ip": ip or next((f"10.0.0.{n}/8" for n in range(1, 255) if f"10.0.0.{n}" not in {str(ipaddress.ip_interface(h["ip"]).ip) for h in candidate["hosts"]}), "")})
    candidate["links"].append({"src": name, "dst": switch})
    apply_spec(candidate)


def remove_host(data):
    candidate = copy.deepcopy(topology_spec)
    name = data.get("name")
    if not name:
        raise ValueError("名称不能为空")

    candidate["hosts"] = [h for h in candidate["hosts"] if h["name"] != name]
    candidate["links"] = [l for l in candidate["links"] if l["src"] != name and l["dst"] != name]
    apply_spec(candidate)


def update_host(data):
    candidate = copy.deepcopy(topology_spec)
    name = data.get("name")
    ip = data.get("ip")
    if not name:
        raise ValueError("名称不能为空")

    target = None
    for host in candidate["hosts"]:
        if host["name"] == name:
            target = host
            break
    if target is None:
        raise ValueError(f"主机不存在：{name}")

    if ip and any(h["name"] != name and h["ip"] == ip for h in candidate["hosts"]):
        raise ValueError(f"IP 已被占用：{ip}")

    target["ip"] = ip or target.get("ip", "")
    apply_spec(candidate)


def add_switch(data):
    candidate = copy.deepcopy(topology_spec)
    name = data.get("name")
    if not name:
        raise ValueError("名称不能为空")

    names = {sw.get("name") for sw in candidate["switches"]} | {h["name"] for h in candidate["hosts"]}
    if name in names:
        raise ValueError(f"名称已存在：{name}，交换机和主机不能重名")

    candidate["switches"].append({"name": name})
    apply_spec(candidate)


def remove_switch(data):
    candidate = copy.deepcopy(topology_spec)
    name = data.get("name")
    if not name:
        raise ValueError("名称不能为空")

    candidate["switches"] = [sw for sw in candidate["switches"] if sw["name"] != name]
    candidate["links"] = [l for l in candidate["links"] if l["src"] != name and l["dst"] != name]
    apply_spec(candidate)


def add_link(data):
    candidate = copy.deepcopy(topology_spec)
    src = data.get("src")
    dst = data.get("dst")
    if not src or not dst:
        raise ValueError("源和目标不能为空")

    names = {sw.get("name") for sw in candidate["switches"]} | {h["name"] for h in candidate["hosts"]}
    if src not in names or dst not in names:
        raise ValueError("unknown node")

    for link in candidate["links"]:
        if {link["src"], link["dst"]} == {src, dst}:
            raise ValueError("链路已存在")

    candidate["links"].append({"src": src, "dst": dst})
    apply_spec(candidate)


def remove_link(data):
    candidate = copy.deepcopy(topology_spec)
    src = data.get("src")
    dst = data.get("dst")
    if not src or not dst:
        raise ValueError("源和目标不能为空")

    candidate["links"] = [
        l for l in candidate["links"]
        if not {l["src"], l["dst"]} == {src, dst}
    ]
    apply_spec(candidate)


def main():
    global net, topology_spec

    print("[control] starting Mininet ...")
    topology_spec = load_saved_spec()
    try:
        net = make_net(topology_spec)
        net.start()
    except Exception as exc:
        print(f"[control] failed to start saved topology: {exc}; using default")
        if net is not None:
            try:
                net.stop()
            except Exception:
                pass
        topology_spec = copy.deepcopy(DEFAULT_TOPOLOGY)
        net = make_net(topology_spec)
        net.start()
    print("[control] Mininet started")

    server = ThreadingHTTPServer((HOST, PORT), ControlHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    print(f"[control] HTTP API: http://{HOST}:{PORT}")
    print("[control] GET  /topology  /topology/spec  /pingall  /health")
    print("[control] POST /link/down  /link/up  /host/down  /host/up")
    print("[control] POST /topology/rebuild  /host/add  /host/remove  /host/update")
    print("[control] POST /switch/add  /switch/remove  /link/add  /link/remove")
    print("[control] Ctrl+C to stop")

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[control] stopping ...")
    finally:
        server.shutdown()
        server.server_close()
        net.stop()
        print("[control] stopped")


if __name__ == "__main__":
    main()
