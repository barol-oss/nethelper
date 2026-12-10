"""Check port-transition forwarding cleanup without importing Linux-only Ryu."""

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


class ControllerTest(unittest.TestCase):
    def setUp(self):
        filename=Path(__file__).resolve().parent.parent / "controller/nethelper_app.py"
        tree=ast.parse(filename.read_text(encoding="utf-8"))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="NetHelperApp")
        methods=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in ("port_status_handler","add_flow")]
        for method in methods:
            method.decorator_list=[]
        self.ns={}
        exec(compile(ast.Module(body=methods,type_ignores=[]),str(filename),"exec"),self.ns)
        self.parser=SimpleNamespace(OFPMatch=Mock(side_effect=lambda **kw:kw),
                                    OFPFlowMod=Mock(side_effect=lambda **kw:kw),
                                    OFPBarrierRequest=Mock(return_value="barrier"),
                                    OFPInstructionActions=Mock(return_value="instruction"))
        self.ofproto=SimpleNamespace(OFPFC_DELETE=3,OFPTT_ALL=255,OFPP_ANY=0xffffffff,
                                     OFPG_ANY=0xffffffff,OFP_NO_BUFFER=0xffffffff,OFPIT_APPLY_ACTIONS=4)
        self.dp=SimpleNamespace(id=1,ofproto_parser=self.parser,ofproto=self.ofproto,send_msg=Mock())

    def test_port_change_deletes_only_owned_inbound_and_outbound_flows(self):
        app=SimpleNamespace(mac_to_port={1:{"aa":2},2:{"bb":1}},_log_event=Mock())
        port=SimpleNamespace(name=b"s1-eth2",port_no=2,config=0,state=0)
        self.ns["port_status_handler"](app,SimpleNamespace(msg=SimpleNamespace(datapath=self.dp,desc=port,reason=2)))
        self.assertNotIn(1,app.mac_to_port)
        self.assertIn(2,app.mac_to_port)
        outbound,inbound=[c.kwargs for c in self.parser.OFPFlowMod.call_args_list]
        self.assertEqual(outbound["out_port"],2)
        self.assertEqual(inbound["match"],{"in_port":2})
        self.assertEqual(outbound["cookie"],0x4E484C32)
        self.assertEqual(outbound["cookie_mask"],0xffffffffffffffff)
        self.assertEqual(self.dp.send_msg.call_args.args,("barrier",))

    def test_learning_cookie_never_tags_table_miss(self):
        self.ns["add_flow"](None,self.dp,1,{},[],buffer_id=0)
        self.assertEqual(self.parser.OFPFlowMod.call_args.kwargs["cookie"],0x4E484C32)
        self.assertEqual(self.parser.OFPFlowMod.call_args.kwargs["buffer_id"],0)
        self.ns["add_flow"](None,self.dp,0,{},[])
        self.assertEqual(self.parser.OFPFlowMod.call_args.kwargs["cookie"],0)
