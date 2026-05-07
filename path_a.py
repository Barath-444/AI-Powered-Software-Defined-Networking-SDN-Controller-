from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types


class PathA(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(PathA, self).__init__(*args, **kwargs)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        # Install default rule: send unmatched packets to controller
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER,
                                          ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)

        # Install path rules (forcing h1→h2 through s1→s2→h2)
        dpid = datapath.id
        if dpid == 1:   # s1
            # traffic from h1 (10.0.0.1) to h2 (10.0.0.2) goes out via s2
            match = parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.2")
            actions = [parser.OFPActionOutput(2)]  # assume port 2 goes to s2
            self.add_flow(datapath, 1, match, actions)

        if dpid == 2:   # s2
            # send packets towards h2
            match = parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.2")
            actions = [parser.OFPActionOutput(2)]  # assume port 2 goes to h2
            self.add_flow(datapath, 1, match, actions)

        # Reverse path (h2→h1)
        if dpid == 2:
            match = parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.1")
            actions = [parser.OFPActionOutput(1)]  # back to s1
            self.add_flow(datapath, 1, match, actions)

        if dpid == 1:
            match = parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.1")
            actions = [parser.OFPActionOutput(1)]  # back to h1
            self.add_flow(datapath, 1, match, actions)

    def add_flow(self, datapath, priority, match, actions):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS,
                                             actions)]
        mod = parser.OFPFlowMod(datapath=datapath, priority=priority,
                                match=match, instructions=inst)
        datapath.send_msg(mod)
