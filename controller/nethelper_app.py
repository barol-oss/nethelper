"""NetHelper 自定义 Ryu App。

功能：
1. L2 学习交换，替代 ryu.app.simple_switch_13；
2. 把交换机连接、端口状态和 OFPErrorMsg 写成结构化事件（logs/ryu_events.jsonl）；
3. 在 127.0.0.1:8090 提供 /flow/error 接口，用于注入必然被 OVS 拒绝的 FlowMod。
"""

import json
import os
import queue
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import (
    CONFIG_DISPATCHER,
    DEAD_DISPATCHER,
    MAIN_DISPATCHER,
    set_ev_cls,
)
from ryu.lib import hub
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import ethernet, packet

BASE_DIR = Path(__file__).resolve().parent.parent
EVENTS_LOG = BASE_DIR / "logs" / "ryu_events.jsonl"
API_HOST = "127.0.0.1"
API_PORT = int(os.getenv("NETHELPER_API_PORT", "8090"))
try:
    EVENTS_LOG_MAX_BYTES = max(
        64 * 1024,
        int(os.getenv("NETHELPER_EVENTS_MAX_BYTES", str(5 * 1024 * 1024))),
    )
except ValueError:
    EVENTS_LOG_MAX_BYTES = 5 * 1024 * 1024

ERROR_TYPE_NAMES = {
    0: "OFPET_HELLO_FAILED",
    1: "OFPET_BAD_REQUEST",
    2: "OFPET_BAD_ACTION",
    3: "OFPET_BAD_INSTRUCTION",
    4: "OFPET_BAD_MATCH",
    5: "OFPET_FLOW_MOD_FAILED",
    6: "OFPET_PORT_MOD_FAILED",
    7: "OFPET_TABLE_MOD_FAILED",
    8: "OFPET_QUEUE_OP_FAILED",
    9: "OFPET_SWITCH_CONFIG_FAILED",
    10: "OFPET_ROLE_REQUEST_FAILED",
    11: "OFPET_METER_MOD_FAILED",
    12: "OFPET_TABLE_FULL",
}

ERROR_CODE_PREFIXES = {
    0: "OFPHFC_",
    1: "OFPBRC_",
    2: "OFPBAC_",
    3: "OFPBIC_",
    4: "OFPBMC_",
    5: "OFPFMFC_",
    6: "OFPPMFC_",
    7: "OFPTMFC_",
    8: "OFPQOFC_",
    9: "OFPSCFC_",
    10: "OFPBRFC_",
    11: "OFPMMFC_",
}


def _enum_names(prefix):
    """从 Ryu 的 ofproto 常量反查名字，避免手写错误码表和各版本编号不一致。"""
    names = {}
    for attr in sorted(dir(ofproto_v1_3)):
        if not attr.startswith(prefix):
            continue
        value = getattr(ofproto_v1_3, attr)
        if isinstance(value, int) and value not in names:
            names[value] = attr
    return names


ERROR_CODE_NAMES = {
    type_code: _enum_names(prefix)
    for type_code, prefix in ERROR_CODE_PREFIXES.items()
}


def error_type_name(type_code):
    return ERROR_TYPE_NAMES.get(type_code, f"UNKNOWN_TYPE_{type_code}")


def error_code_name(type_code, code):
    names = ERROR_CODE_NAMES.get(type_code) or {}
    return names.get(code, f"UNKNOWN_CODE_{code}")


def to_dpid(value):
    """把前端或后端传来的 dpid 统一成整数。"""
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    return int(text)


class NetHelperApp(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(NetHelperApp, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        self.dp_lock = threading.Lock()
        self.event_lock = threading.Lock()
        self.api_jobs = queue.Queue()
        self._prepared_log()
        self._start_api()
        self.api_thread = hub.spawn(self._api_loop)

    # ---------- 结构化事件 ----------

    def _prepared_log(self):
        EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)

    def _rotate_log_if_needed(self):
        """事件文件超过阈值时轮转为 .1，只保留一份备份。"""
        try:
            if not EVENTS_LOG.exists():
                return
            if EVENTS_LOG.stat().st_size < EVENTS_LOG_MAX_BYTES:
                return
            backup = EVENTS_LOG.with_name(EVENTS_LOG.name + ".1")
            if backup.exists():
                backup.unlink()
            EVENTS_LOG.replace(backup)
            self.logger.info("rotated event log to %s", backup)
        except OSError as exc:
            self.logger.warning("failed to rotate event log: %s", exc)

    def _log_event(self, event, **fields):
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "event": event,
        }
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False)
        try:
            with self.event_lock:
                self._rotate_log_if_needed()
                with EVENTS_LOG.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        except OSError as exc:
            self.logger.warning("failed to write event log: %s", exc)

    # ---------- OpenFlow 事件 ----------

    def add_flow(self, datapath, priority, match, actions, buffer_id=None):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        if buffer_id is not None and buffer_id != ofproto.OFP_NO_BUFFER:
            mod = parser.OFPFlowMod(
                datapath=datapath,
                buffer_id=buffer_id,
                cookie=0x4E484C32 if priority == 1 else 0,
                priority=priority,
                match=match,
                instructions=inst,
            )
        else:
            mod = parser.OFPFlowMod(
                datapath=datapath,
                priority=priority,
                cookie=0x4E484C32 if priority == 1 else 0,
                match=match,
                instructions=inst,
            )
        datapath.send_msg(mod)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        with self.dp_lock:
            self.datapaths[datapath.id] = datapath
        self.mac_to_port.pop(datapath.id, None)

        ports = []
        for port in getattr(msg, "ports", []) or []:
            name = port.name
            if isinstance(name, bytes):
                name = name.decode("utf-8", "replace")
            ports.append({"port_no": port.port_no, "name": name})

        self._log_event(
            "switch_connect",
            dpid=datapath.id,
            address=str(datapath.address),
            ports=ports,
        )

        match = parser.OFPMatch()
        actions = [
            parser.OFPActionOutput(
                ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER
            )
        ]
        self.add_flow(datapath, 0, match, actions)

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        port = msg.desc
        name = port.name
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")

        self._log_event(
            "port_status",
            dpid=datapath.id,
            port_no=port.port_no,
            name=name,
            reason=msg.reason,
            config=port.config,
            state=port.state,
        )
        # Port transitions invalidate L2 learning; preserve table-miss and any
        # flows owned by other applications. The cookie identifies our flows.
        self.mac_to_port.pop(datapath.id, None)
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        for incoming in (False, True):
            match = parser.OFPMatch(in_port=port.port_no) if incoming else parser.OFPMatch()
            datapath.send_msg(parser.OFPFlowMod(
                datapath=datapath, command=ofproto.OFPFC_DELETE,
                cookie=0x4E484C32, cookie_mask=0xFFFFFFFFFFFFFFFF,
                table_id=ofproto.OFPTT_ALL,
                out_port=ofproto.OFPP_ANY if incoming else port.port_no,
                out_group=ofproto.OFPG_ANY, match=match,
            ))
        datapath.send_msg(parser.OFPBarrierRequest(datapath))

    @set_ev_cls(ofp_event.EventOFPErrorMsg, [CONFIG_DISPATCHER, MAIN_DISPATCHER])
    def error_msg_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        data = getattr(msg, "data", b"") or b""
        if isinstance(data, bytes):
            data_hex = data.hex()
        else:
            data_hex = str(data)

        self._log_event(
            "ofp_error",
            dpid=datapath.id,
            type=msg.type,
            type_name=error_type_name(msg.type),
            code=msg.code,
            code_name=error_code_name(msg.type, msg.code),
            xid=getattr(msg, "xid", None),
            data=data_hex,
        )
        self.logger.warning(
            "OFPErrorMsg dpid=%s %s/%s xid=%s",
            datapath.id,
            error_type_name(msg.type),
            error_code_name(msg.type, msg.code),
            getattr(msg, "xid", None),
        )

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def state_change_handler(self, ev):
        datapath = ev.datapath
        if ev.state != DEAD_DISPATCHER:
            return
        with self.dp_lock:
            if self.datapaths.get(datapath.id) is not datapath:
                return  # An old session must not remove a reconnected switch.
            self.datapaths.pop(datapath.id, None)
        self.mac_to_port.pop(datapath.id, None)
        self._log_event("switch_disconnect", dpid=datapath.id)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match["in_port"]

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None or eth.ethertype == 0x88cc:
            return

        dst = eth.dst
        src = eth.src

        dpid = datapath.id
        self.mac_to_port.setdefault(dpid, {})
        self.mac_to_port[dpid][src] = in_port

        if dst in self.mac_to_port[dpid]:
            out_port = self.mac_to_port[dpid][dst]
        else:
            out_port = ofproto.OFPP_FLOOD

        actions = [parser.OFPActionOutput(out_port)]

        if out_port != ofproto.OFPP_FLOOD:
            match = parser.OFPMatch(in_port=in_port, eth_dst=dst)
            if msg.buffer_id != ofproto.OFP_NO_BUFFER:
                self.add_flow(
                    datapath, 1, match, actions, msg.buffer_id
                )
                return
            self.add_flow(datapath, 1, match, actions)

        data = None
        if msg.buffer_id == ofproto.OFP_NO_BUFFER:
            data = msg.data

        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data,
        )
        datapath.send_msg(out)

    # ---------- 流表错误注入 API ----------

    def _api_loop(self):
        """在 Ryu 的事件循环里执行注入请求，避免跨线程操作 datapath。"""
        while True:
            try:
                dpid, result = self.api_jobs.get_nowait()
            except queue.Empty:
                hub.sleep(0.1)
                continue

            try:
                if result["done"].is_set():
                    continue
                result["xid"] = self._send_bad_flow(dpid)
                result["ok"] = True
                result["status"] = 200
            except LookupError as exc:
                result["ok"] = False
                result["status"] = 404
                result["error"] = str(exc)
            except Exception as exc:
                result["ok"] = False
                result["status"] = 500
                result["error"] = str(exc)
            finally:
                result["done"].set()

    def inject_flow_error(self, dpid):
        """HTTP 线程调用：把请求转发给 Ryu 事件循环并等待结果。"""
        result = {
            "done": threading.Event(),
            "ok": False,
            "status": 500,
            "error": "timeout waiting for ryu event loop",
            "xid": None,
        }
        self.api_jobs.put((dpid, result))
        if not result["done"].wait(5):
            result["done"].set()  # Do not send an expired job later.
        return result

    def _send_bad_flow(self, dpid):
        """下发一个 match 不满足前置条件的 FlowMod，触发 OFPErrorMsg。

        ip_proto 必须配合 eth_type=IPv4/IPv6 使用，缺少 eth_type 时
        OVS 会直接拒绝并返回 OFPET_BAD_MATCH / OFPBMC_BAD_PREREQ。
        """
        with self.dp_lock:
            datapath = self.datapaths.get(dpid)
        if datapath is None:
            raise LookupError(f"datapath not connected: {dpid}")

        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        msg = parser.OFPFlowMod(
            datapath=datapath,
            cookie=0x4E48454C,
            command=ofproto.OFPFC_ADD,
            idle_timeout=0,
            hard_timeout=0,
            priority=100,
            buffer_id=ofproto.OFP_NO_BUFFER,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
            match=parser.OFPMatch(ip_proto=6),
            instructions=[],
        )
        datapath.set_xid(msg)  # Share the datapath sequence with ordinary FlowMods.
        datapath.send_msg(msg)

        self._log_event(
            "flow_error_inject",
            dpid=dpid,
            xid=msg.xid,
            match="ip_proto=6",
            priority=100,
        )
        return msg.xid

    def _start_api(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "NetHelperRyuAPI/0.1"

            def log_message(self, fmt, *args):
                app.logger.debug("[ryu-api] " + (fmt % args))

            def _json(self, status, payload):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/health":
                    with app.dp_lock:
                        dpids = sorted(app.datapaths.keys())
                    self._json(
                        200,
                        {
                            "ok": True,
                            "service": "nethelper-ryu-app",
                            "datapaths": dpids,
                        },
                    )
                    return
                self._json(404, {"ok": False, "error": "not found"})

            def do_POST(self):
                path = urlparse(self.path).path
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length) if length > 0 else b"{}"
                    data = json.loads(raw.decode("utf-8") or "{}")
                except Exception as exc:
                    self._json(
                        400, {"ok": False, "error": f"invalid JSON: {exc}"}
                    )
                    return

                if path != "/flow/error":
                    self._json(404, {"ok": False, "error": "not found"})
                    return

                try:
                    dpid = to_dpid(data.get("dpid"))
                except (AttributeError, KeyError, TypeError, ValueError):
                    self._json(
                        400, {"ok": False, "error": "dpid is required"}
                    )
                    return

                result = app.inject_flow_error(dpid)
                if not result.get("ok"):
                    self._json(
                        result.get("status") or 500,
                        {
                            "ok": False,
                            "dpid": dpid,
                            "error": result.get("error") or "inject failed",
                        },
                    )
                    return

                self._json(
                    200,
                    {
                        "ok": True,
                        "dpid": dpid,
                        "xid": result.get("xid"),
                        "match": "ip_proto=6",
                        "note": "flow mod sent, expect OFPET_BAD_MATCH / OFPBMC_BAD_PREREQ",
                    },
                )

        server = ThreadingHTTPServer((API_HOST, API_PORT), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.logger.info("NetHelper event API on http://%s:%s", API_HOST, API_PORT)
