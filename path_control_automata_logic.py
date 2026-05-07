import time
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER
from ryu.controller.handler import set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types
from ryu.lib.hub import spawn

class PathController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(PathController, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        
        self.monitor_thread = spawn(self._monitor)
        self.stats = {}
        self.automaton_state = "NORMAL"
        self.monitored_dpid = 1
        self.path_a_port = 2

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        self.mac_to_port.setdefault(datapath.id, {})
        parser = datapath.ofproto_parser
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(datapath.ofproto.OFPP_CONTROLLER,
                                          datapath.ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)
        self.logger.info("Switch %s connected.", datapath.id)

    def add_flow(self, datapath, priority, match, actions):
        inst = [datapath.ofproto_parser.OFPInstructionActions(datapath.ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = datapath.ofproto_parser.OFPFlowMod(datapath=datapath, priority=priority,
                                                match=match, instructions=inst)
        datapath.send_msg(mod)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        in_port = msg.match['in_port']
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        
        dpid = datapath.id
        src, dst = eth.src, eth.dst
        self.mac_to_port[dpid][src] = in_port
        out_port = self.mac_to_port[dpid].get(dst, datapath.ofproto.OFPP_FLOOD)
        actions = [datapath.ofproto_parser.OFPActionOutput(out_port)]

        if out_port != datapath.ofproto.OFPP_FLOOD:
            match = datapath.ofproto_parser.OFPMatch(in_port=in_port, eth_dst=dst, eth_src=src)
            self.add_flow(datapath, 1, match, actions)

        out = datapath.ofproto_parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id,
                                                   in_port=in_port, actions=actions, data=msg.data)
        datapath.send_msg(out)

    def _monitor(self):
        while True:
            if self.monitored_dpid in self.datapaths:
                self._request_stats(self.datapaths[self.monitored_dpid])
            from ryu.lib import hub
            hub.sleep(5)

    def _request_stats(self, datapath):
        req = datapath.ofproto_parser.OFPPortStatsRequest(datapath, 0, datapath.ofproto.OFPP_ANY)
        datapath.send_msg(req)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply_handler(self, ev):
        for stat in ev.msg.body:
            if ev.msg.datapath.id == self.monitored_dpid and stat.port_no == self.path_a_port:
                key = (ev.msg.datapath.id, stat.port_no)
                if key in self.stats:
                    prev_bytes = self.stats[key]['tx_bytes']
                    
                    delta_bytes = stat.tx_bytes - prev_bytes
                    delta_time = time.time() - self.stats[key]['time']

                    if delta_time > 0:
                        bw = (delta_bytes * 8) / (delta_time * 1000000)
                        self.logger.info("Current Bandwidth on Path A: %.2f Mbps", bw)

                        # ### THE FINAL, ROBUST FIX IS HERE ###
                        # Only check for congestion if there's significant traffic.
                        # This prevents the false positive at startup.
                        IDLE_THRESHOLD = 0.5 # 0.5 Mbps
                        if bw > IDLE_THRESHOLD:
                            self._update_automaton_state(bw)
                        else:
                            # If traffic has stopped and we were congested, reset to normal.
                            if self.automaton_state == "CONGESTED":
                                self.logger.info("Network is idle. Resetting state to NORMAL.")
                                self.automaton_state = "NORMAL"

                self.stats[key] = {'tx_bytes': stat.tx_bytes, 'time': time.time()}

    def _update_automaton_state(self, current_bandwidth):
        CONGESTION_THRESHOLD = 6.0
        if self.automaton_state == "NORMAL" and current_bandwidth < CONGESTION_THRESHOLD:
            self.automaton_state = "CONGESTED"
            self.logger.warning("!!! CONGESTION DETECTED on Path A (Bandwidth: %.2f Mbps) !!!", current_bandwidth)