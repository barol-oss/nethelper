"""Evidence selection and conservative offline diagnostics (no network side effects)."""

import copy
import re
import shlex
from datetime import datetime


def parse_timestamp(value):
    # Older log files used naive local timestamps; preserve compatibility.
    return datetime.fromisoformat(value).astimezone()


def correlated_events(items, event):
    """Keep this observation's time window; correlate FlowMod replies by dpid/xid."""
    metadata = event.get("metadata") or {}
    if isinstance(metadata, str):
        import json
        metadata = json.loads(metadata or "{}")
    started = metadata.get("started_at") or event.get("created_at")
    request = metadata.get("control") or {}
    result = []
    for item in items:
        record = item["event"]
        if started:
            try:
                if parse_timestamp(record.get("ts", "")) < parse_timestamp(started):
                    continue
            except (ValueError, TypeError):
                continue
        if record.get("event") in ("flow_error_inject",):
            continue  # The test harness action is not diagnostic evidence.
        if event.get("type") == "flow_error" and record.get("event") == "ofp_error":
            if str(record.get("dpid")) != str(request.get("dpid")):
                continue
            if record.get("xid") != request.get("xid"):
                continue
        result.append(item)
    return result[-80:]


def model_evidence(snapshot):
    """Do not disclose injection labels or internal action metadata to the model."""
    result = copy.deepcopy(snapshot)
    result.pop("event", None)
    result.pop("baseline", None)
    for host in result.get("topology", {}).get("hosts", []):
        host.pop("injected_status", None)
    for link in result.get("topology", {}).get("links", []):
        link.pop("injected_status", None)
    return result


def offline_analysis(snapshot):
    """Rule fallback diagnoses observations; it never treats an injection as proof."""
    topology = snapshot.get("topology") or {}
    ping = snapshot.get("ping") or {}
    events = snapshot.get("structured_events", {}).get("items", [])
    errors = [item for item in events if item["event"].get("event") == "ofp_error"]
    switches = {item["name"] for item in topology.get("switches", [])}
    down_hosts = [h["name"] for h in topology.get("hosts", []) if h.get("status") == "down"]
    down_links = [l for l in topology.get("links", []) if l.get("status") == "down"
                  and l["src"] in switches and l["dst"] in switches]
    disconnected = [s["name"] for s in topology.get("switches", []) if s.get("connected") is False]
    complete = ping.get("available", True) and ping.get("complete", True) and ping.get("total", 0) > 0
    healthy = complete and ping.get("received") == ping.get("total")
    evidence = [f"连通性：{ping.get('received', 0)}/{ping.get('total', 0)} 条通路可达"]
    result = {
        "fault_type": "unknown", "confidence": 0.25,
        "root_cause": "证据不足，暂不能确认故障原因",
        "evidence": evidence,
        "suggested_commands": [{"purpose": "查看交换机与端口（虚拟机宿主 shell）",
                                "command": "sudo ovs-vsctl show", "risk": "low"}],
        "verification": ["人工处理后点击“检查当前网络”，重新采集状态与连通性"],
        "need_more_info": [],
        "affected_devices": [],
    }
    causes, kinds = [], []
    if down_hosts:
        kinds.append("host_unreachable")
        causes.append("主机接入接口异常：" + ", ".join(down_hosts))
    if down_links:
        kinds.append("link_down")
        causes.append("交换机链路异常：" + ", ".join(f"{l['src']}-{l['dst']}" for l in down_links))
    if errors:
        kinds.append("flow_error")
        causes.append("当前采集窗口内存在 OpenFlow 错误回复")
        for item in errors[-3:]:
            record = item["event"]
            evidence.append(f"事件行 {item['line_no']}：dpid={record.get('dpid')} xid={record.get('xid')} "
                            f"{record.get('type_name', record.get('type'))}/{record.get('code_name', record.get('code'))}")
    if disconnected:
        causes.append("控制器连接异常：" + ", ".join(disconnected))
    if causes:
        # 多个故障同时存在时用 + 连接，而不是直接归为 unknown
        result.update(fault_type=("+".join(kinds) if kinds and not disconnected else "unknown"),
                      confidence=0.7, root_cause="；".join(causes))
        evidence.extend(causes)
        devices = set(down_hosts + disconnected)
        for link in down_links:
            devices.update((link["src"], link["dst"]))
        for item in errors:
            for switch in topology.get("switches", []):
                try:
                    raw = str(switch.get("dpid", ""))
                    dpid = int(raw, 16) if len(raw) == 16 or raw.startswith("0x") else int(raw)
                    if dpid == int(item["event"].get("dpid")):
                        devices.add(switch["name"])
                except (ValueError, TypeError):
                    pass
        result["affected_devices"] = sorted(devices)
        for device in sorted(devices & switches):
            result["suggested_commands"].append({
                "purpose": f"查看 {device} 端口实际状态（虚拟机宿主 shell）",
                "command": f"sudo ovs-ofctl -O OpenFlow13 dump-ports-desc {shlex.quote(device)}", "risk": "low"})
        for host in topology.get("hosts", []):
            if host["name"] in devices and isinstance(host.get("pid"), int) and host["pid"] > 0:
                result["suggested_commands"].append({
                    "purpose": f"查看 {host['name']} 接口（虚拟机宿主 shell；pid 仅对应快照时的主机进程，重建后需重新采集）",
                    "command": f"sudo nsenter -t {host['pid']} -n ip -br addr", "risk": "low"})
    elif healthy:
        result.update(fault_type="normal", confidence=0.7,
                      root_cause="本次连通性检测全部通过，采集窗口内未发现明确故障证据")
    else:
        result["need_more_info"].append("补充实际端口状态、控制器错误日志，并完成全部主机通路检测")
    for warning in snapshot.get("warnings", []):
        result["need_more_info"].append(warning)
    if snapshot.get("warnings") or topology.get("available") is False or not complete:
        result["confidence"] = min(result["confidence"], 0.4)
        if result["fault_type"] == "normal":
            result.update(fault_type="unknown", root_cause="已有检测通过，但证据不完整，不能确认网络正常")
    return result


def constrain_analysis(result, snapshot):
    """Never confirm normal operation from incomplete or contradictory observations."""
    result = copy.deepcopy(result)
    topology = snapshot.get("topology") or {}
    ping = snapshot.get("ping") or {}
    warnings = list(snapshot.get("warnings") or [])
    if (not topology.get("switches") or not topology.get("hosts")
            or any(h.get("status") == "unknown" for h in topology.get("hosts", []))
            or any(l.get("status") == "unknown" for l in topology.get("links", []))):
        warnings.append("拓扑或实际端口观测不完整")
    if not ping.get("available", True) or not ping.get("complete", True) or ping.get("total", 0) == 0:
        warnings.append("连通性检测未完成")
    result["need_more_info"] = list(dict.fromkeys(list(result.get("need_more_info") or []) + warnings))
    if warnings:
        result["confidence"] = min(result["confidence"], 0.4)
    abnormalities = (any(h.get("status") == "down" for h in topology.get("hosts", []))
                     or any(l.get("status") == "down" for l in topology.get("links", []))
                     or any(s.get("connected") is False for s in topology.get("switches", []))
                     or any(i["event"].get("event") == "ofp_error" for i in snapshot.get("structured_events", {}).get("items", [])))
    if result["fault_type"] in ("normal", "link_up", "host_up") and (
            warnings or abnormalities or ping.get("received") != ping.get("total")):
        result.update(fault_type="unknown", confidence=min(result["confidence"], 0.4),
                      root_cause="现有证据不足以确认正常或恢复，请核查异常与缺失信息")
    result["suggested_commands"] = result.get("suggested_commands", [])[:10]
    return result


def command_risk(command, proposed):
    """Raise obvious mutation risks even if the model labels them low."""
    if re.search(r"\b(rm|reboot|shutdown|mkfs)\b|\b(del-flows|del-br|del-port|flush)\b", command):
        return "high"
    if re.search(r"\b(mod-port|add-flow|add-flows|mod-flows|config|set)\b", command):
        return "high" if proposed == "high" else "medium"
    return proposed
