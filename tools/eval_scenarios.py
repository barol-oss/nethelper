#!/usr/bin/env python3
"""NetHelper 固定故障场景评测。

在 Ubuntu 虚拟机中、三个服务都启动后运行：

    python3 tools/eval_scenarios.py

流程：按场景先做 setup（直接调 Mininet 控制服务，不写业务历史），
再通过后端触发故障、调用分析、比对 fault_type，最后 cleanup 恢复网络。
结果同时打印到终端并写入 logs/eval_report.json。

场景来源有两种：
- 默认读取 tools/scenarios.json（固定节点名，需与当前拓扑一致）；
- 加 --auto 时按后端 /api/topology 自动生成场景，适配任意自定义拓扑。
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SCENARIOS = BASE_DIR / "tools" / "scenarios.json"
DEFAULT_OUT = BASE_DIR / "logs" / "eval_report.json"
HTTP = requests.Session()


def authenticate(backend, username="", password=""):
    """为后端评测请求建立登录会话（支持传参、环境变量或自动使用评测账号）。"""
    base = backend.rstrip("/")
    if username and password:
        res = HTTP.post(f"{base}/api/auth/login", json={"username": username, "password": password}, timeout=15)
        if res.status_code != 200:
            detail = res.json().get("detail") if res.headers.get("content-type", "").startswith("application/json") else res.text
            raise SystemExit(f"评测登录失败（HTTP {res.status_code}）：{detail}")
        return
    # 未显式传账号时，尝试使用专用评测账号登录或自动注册
    creds = {"username": "eval_runner", "password": "EvalRunner@123"}
    res = HTTP.post(f"{base}/api/auth/login", json=creds, timeout=15)
    if res.status_code == 200:
        return
    reg = HTTP.post(f"{base}/api/auth/register", json=creds, timeout=15)
    if reg.status_code != 200:
        raise SystemExit("后端需要登录，请使用 --username 和 --password 指定已有账号")


def fetch_topology(backend, timeout=15):
    """读取当前运行拓扑，用于自动生成场景和预检节点名。"""
    response = HTTP.get(f"{backend}/api/topology", timeout=timeout)
    response.raise_for_status()
    topology = response.json().get("topology")
    if not isinstance(topology, dict) or not topology.get("switches"):
        raise SystemExit("后端没有返回有效拓扑，请先启动 Mininet 控制服务并确认拓扑已建立")
    return topology


def switch_links(topology):
    """只保留交换机之间的链路，主机接入链路不参与链路故障场景。"""
    switches = {item.get("name") for item in topology.get("switches", [])}
    pairs = []
    for link in topology.get("links", []):
        src, dst = link.get("src"), link.get("dst")
        if src in switches and dst in switches:
            pairs.append((src, dst))
    return pairs


def build_auto_scenarios(topology):
    """按当前拓扑生成场景，节点名不写死，适配任意自定义拓扑。"""
    switches = [
        item["name"] for item in topology.get("switches", []) if item.get("name")
    ]
    hosts = [item["name"] for item in topology.get("hosts", []) if item.get("name")]
    links = switch_links(topology)

    scenarios = [{"name": "正常网络基线", "trigger": {"type": "observe", "src": "", "dst": ""}, "expected": "normal"}]
    for src, dst in links[:2]:
        scenarios.append(
            {
                "name": f"链路断开 {src}-{dst}",
                "trigger": {"type": "link_down", "src": src, "dst": dst},
                "expected": "link_down",
                "cleanup": [
                    {"endpoint": "/link/up", "payload": {"src": src, "dst": dst}}
                ],
            }
        )

    if links:
        src, dst = links[0]
        scenarios.append(
            {
                "name": f"链路恢复 {src}-{dst}",
                "setup": [
                    {"endpoint": "/link/down", "payload": {"src": src, "dst": dst}}
                ],
                "trigger": {"type": "link_up", "src": src, "dst": dst},
                "expected": "normal",
                "cleanup": [
                    {"endpoint": "/link/up", "payload": {"src": src, "dst": dst}}
                ],
            }
        )

    for host in hosts[:3]:
        scenarios.append(
            {
                "name": f"主机不可达 {host}",
                "trigger": {"type": "host_down", "src": host},
                "expected": "host_unreachable",
                "cleanup": [{"endpoint": "/host/up", "payload": {"host": host}}],
            }
        )

    if hosts:
        host = hosts[0]
        scenarios.append(
            {
                "name": f"主机恢复 {host}",
                "setup": [{"endpoint": "/host/down", "payload": {"host": host}}],
                "trigger": {"type": "host_up", "src": host},
                "expected": "normal",
                "cleanup": [{"endpoint": "/host/up", "payload": {"host": host}}],
            }
        )

    for switch in switches[:3]:
        scenarios.append(
            {
                "name": f"流表错误 {switch}",
                "trigger": {"type": "flow_error", "src": switch},
                "expected": "flow_error",
            }
        )

    scenarios.append({"name": "旧流表错误不应干扰当前检查",
                      "trigger": {"type": "observe", "src": "", "dst": ""}, "expected": "normal"})
    if links and hosts:
        src, dst = links[0]
        host = hosts[-1]
        scenarios.append({"name": "主机与链路复合故障", "expected": "unknown",
            "setup": [{"endpoint": "/host/down", "payload": {"host": host}}],
            "trigger": {"type": "link_down", "src": src, "dst": dst},
            "expected_devices": [host, src, dst],
            "cleanup": [{"endpoint": "/host/up", "payload": {"host": host}},
                        {"endpoint": "/link/up", "payload": {"src": src, "dst": dst}}]})
    return scenarios


def validate_scenarios(scenarios, topology):
    """预检场景引用的节点，避免所有场景因节点名不存在而一起报错。"""
    switches = {item.get("name") for item in topology.get("switches", [])}
    hosts = {item.get("name") for item in topology.get("hosts", [])}
    pairs = {tuple(sorted(pair)) for pair in switch_links(topology)}

    problems = []
    for index, scenario in enumerate(scenarios, 1):
        trigger = scenario.get("trigger") or {}
        kind = trigger.get("type")
        src, dst = trigger.get("src"), trigger.get("dst")

        if kind in ("link_down", "link_up"):
            if not src or not dst or tuple(sorted((src, dst))) not in pairs:
                problems.append(
                    f"[{index}] {scenario.get('name')}: 当前拓扑没有交换机链路 {src}-{dst}"
                )
        elif kind in ("host_down", "host_up"):
            if src not in hosts:
                problems.append(
                    f"[{index}] {scenario.get('name')}: 当前拓扑没有主机 {src}"
                )
        elif kind == "flow_error":
            if src not in switches:
                problems.append(
                    f"[{index}] {scenario.get('name')}: 当前拓扑没有交换机 {src}"
                )
        elif kind != "observe":
            problems.append(f"[{index}] 不支持的触发类型：{kind}")
        if scenario.get("expected") not in {"normal", "unknown", "link_down", "link_up", "host_unreachable", "host_up", "flow_error"}:
            problems.append(f"[{index}] 无效的预期类型")
        for step in scenario.get("setup", []) + scenario.get("cleanup", []):
            if step.get("endpoint") not in {"/link/up", "/link/down", "/host/up", "/host/down"}:
                problems.append(f"[{index}] 不支持的准备或清理操作")

    if problems:
        raise SystemExit(
            "场景与当前拓扑不匹配：\n"
            + "\n".join(problems)
            + f"\n当前交换机：{sorted(switches)}"
            + f"\n当前主机：{sorted(hosts)}"
            + "\n请修改 tools/scenarios.json，或加 --auto 按当前拓扑自动生成场景。"
        )


def post_json(url, payload, timeout=120):
    response = HTTP.post(url, json=payload, timeout=timeout)
    data = response.json()
    if response.status_code >= 400 or not data.get("ok", True):
        detail = data.get("detail") or data.get("error") or f"HTTP {response.status_code}"
        raise RuntimeError(detail)
    return data


def apply_steps(control, steps, best_effort=False):
    errors = []
    for step in steps or []:
        try:
            post_json(f"{control}{step['endpoint']}", step.get("payload") or {}, timeout=30)
        except Exception as exc:
            if not best_effort:
                raise
            errors.append(str(exc))
    if errors:
        raise RuntimeError("；".join(errors))


def run_scenario(scenario, backend, control, settle):
    result = {
        "name": scenario["name"],
        "expected": scenario["expected"],
        "trigger": scenario["trigger"],
        "status": "error",
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }

    try:
        apply_steps(control, scenario.get("setup"))
        if settle > 0:
            time.sleep(settle)
        data = post_json(f"{backend}/api/faults/trigger", scenario["trigger"], timeout=60)
        event_id = data.get("event_id")
        result["event_id"] = event_id
        if not event_id:
            raise RuntimeError("trigger did not return event_id")

        analysis_data = post_json(
            f"{backend}/api/analyze", {"event_id": event_id}, timeout=180
        )
        analysis = analysis_data.get("analysis") or {}
        predicted = analysis.get("fault_type")
        expected_devices = scenario.get("expected_devices")
        if expected_devices is None:
            trigger = scenario["trigger"]
            expected_devices = ([trigger["src"], trigger["dst"]] if trigger["type"] == "link_down"
                                else [trigger["src"]] if trigger["type"] in ("host_down", "flow_error") else [])
        device_match = set(expected_devices) == set(analysis.get("affected_devices") or [])
        result.update(
            {
                "status": "pass" if predicted == scenario["expected"] and analysis_data.get("source") == "llm" else "fallback" if analysis_data.get("source") != "llm" else "fail",
                "pipeline_pass": predicted == scenario["expected"],
                "predicted": predicted,
                "confidence": analysis.get("confidence"),
                "source": analysis_data.get("source"),
                "llm_error": analysis_data.get("llm_error"),
                "warnings": analysis_data.get("warnings") or [],
                "duration_ms": analysis_data.get("duration_ms"),
                "root_cause": analysis.get("root_cause"),
                "evidence": analysis.get("evidence"),
                "suggested_commands": analysis.get("suggested_commands"),
                "expected_devices": expected_devices,
                "predicted_devices": analysis.get("affected_devices") or [],
                "device_match": device_match,
            }
        )
    except Exception as exc:  # 单个场景失败不影响后续场景
        result["error"] = str(exc)
    finally:
        try:
            apply_steps(control, scenario.get("cleanup"), best_effort=True)
        except Exception as exc:
            result["cleanup_error"] = str(exc)
            result["status"] = "error"

    return result


def main():
    parser = argparse.ArgumentParser(description="NetHelper 固定故障场景评测")
    parser.add_argument("--backend", default="http://127.0.0.1:8001")
    parser.add_argument("--control", default="http://127.0.0.1:9000")
    parser.add_argument("--scenarios", default=str(DEFAULT_SCENARIOS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--settle", type=float, default=0.0, help="准备操作完成后、触发前等待秒数")
    parser.add_argument("--dry-run", action="store_true", help="只校验场景文件并打印计划")
    parser.add_argument("--username", default=os.getenv("NETHELPER_USER", ""), help="后端登录用户名")
    parser.add_argument("--password", default=os.getenv("NETHELPER_PASSWORD", ""), help="后端登录密码")
    parser.add_argument(
        "--auto",
        action="store_true",
        help="按当前拓扑自动生成场景，忽略 --scenarios 指定的文件",
    )
    args = parser.parse_args()

    if not args.dry_run:
        authenticate(args.backend, args.username, args.password)

    scenarios_path = Path(args.scenarios)
    if args.auto:
        scenarios = build_auto_scenarios(fetch_topology(args.backend))
        if not scenarios:
            raise SystemExit("当前拓扑没有可用场景，至少需要一条交换机链路或一台主机")
    else:
        scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))
        if not isinstance(scenarios, list) or not scenarios:
            raise SystemExit("场景文件必须是非空 JSON 数组")
        if args.dry_run:
            spec = json.loads((BASE_DIR / "data" / "topology.json").read_text(encoding="utf-8"))
            validate_scenarios(scenarios, spec)
        else:
            validate_scenarios(scenarios, fetch_topology(args.backend))

    if args.dry_run:
        for index, scenario in enumerate(scenarios, 1):
            print(f"[{index}/{len(scenarios)}] {scenario['name']} -> 期望 {scenario['expected']}")
        print(f"共 {len(scenarios)} 个场景，场景文件校验通过")
        return 0

    baseline = requests.get(f"{args.control.rstrip('/')}/snapshot", timeout=40)
    baseline.raise_for_status()
    baseline = baseline.json()
    ping = baseline.get("ping", {})
    topo = baseline.get("topology", {})
    if (baseline.get("warnings") or not ping.get("complete") or not ping.get("total")
            or ping.get("received") != ping.get("total")
            or any(l.get("status") != "up" for l in topo.get("links", []))
            or any(s.get("connected") is not True for s in topo.get("switches", []))):
        raise SystemExit("评测前网络基线不正常或采集不完整，请先恢复网络并完成服务检查")

    results = []
    for index, scenario in enumerate(scenarios, 1):
        print(f"[{index}/{len(scenarios)}] {scenario['name']} ...", end=" ", flush=True)
        result = run_scenario(
            scenario,
            args.backend.rstrip("/"),
            args.control.rstrip("/"),
            args.settle,
        )
        results.append(result)
        if result["status"] == "pass":
            print(
                "PASS  predicted={} source={} conf={}".format(
                    result.get("predicted"),
                    result.get("source"),
                    result.get("confidence"),
                )
            )
        elif result["status"] == "fail":
            print(
                "FAIL  expected={} predicted={} source={}".format(
                    result["expected"],
                    result.get("predicted"),
                    result.get("source"),
                )
            )
        elif result["status"] == "fallback":
            print(f"FALLBACK 非大模型结果，不计入模型通过数：{result.get('predicted')}")
        else:
            print(f"ERROR {result.get('error')}")
        if result.get("cleanup_error"):
            print(f"清理失败，已停止后续场景：{result['cleanup_error']}")
            break

    total = len(results)
    passed = sum(1 for item in results if item["status"] == "pass")
    failed = sum(1 for item in results if item["status"] == "fail")
    fallback = sum(1 for item in results if item["status"] == "fallback")
    errors = total - passed - failed - fallback
    llm_results = [item for item in results if item.get("source") == "llm" and item["status"] != "error"]
    accuracy = passed / len(llm_results) if llm_results else None

    by_source = {}
    for item in results:
        key = item.get("source") or "error"
        by_source[key] = by_source.get(key, 0) + 1

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "backend": args.backend,
        "control": args.control,
        "total": total,
        "planned_total": len(scenarios),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "fallback": fallback,
        "llm_accuracy": round(accuracy, 4) if accuracy is not None else None,
        "llm_coverage": round(len(llm_results) / total, 4) if total else 0,
        "device_accuracy": round(sum(bool(i.get("device_match")) for i in llm_results) / len(llm_results), 4) if llm_results else None,
        "mean_llm_duration_ms": round(sum(i.get("duration_ms") or 0 for i in llm_results) / len(llm_results)) if llm_results else None,
        "overall_pass_rate": round(passed / total, 4) if total else 0,
        "pipeline_passed": sum(bool(item.get("pipeline_pass")) for item in results),
        "evaluation_mode": "observation_only_no_injection_labels",
        "by_source": by_source,
        "results": results,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print()
    print(
        f"真实模型通过 {passed}/{total} | 模型准确率 {accuracy if accuracy is not None else 'N/A'}"
        f" | 回退 {fallback} | 失败 {failed} | 错误 {errors} | 来源 {by_source}"
    )
    print(f"报告已写入：{out_path}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
