import time
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, DEAD_DISPATCHER
from ryu.controller.handler import set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types
from ryu.lib.hub import spawn

class PathController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(PathController, self).__init__(*args, **kwargs)
        self.datapaths = {}
        self.mac_to_port = {}
        
        self.monitor_thread = spawn(self._monitor)
        self.stats = {}
        self.automaton_state = "NORMAL"
        
        self.monitored_dpid = 1
        self.path_a_port = 2
        self.path_b_port = 3
        self.host_entry_port = 1

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        dpid = datapath.id
        self.datapaths[dpid] = datapath
        self.mac_to_port.setdefault(dpid, {})
        self.logger.info('Registered switch: %s', dpid)

        # ### CRITICAL CHANGE: REMOVED PROACTIVE REROUTING ###
        # We let the controller act as a simple L2 switch first.
        # This allows ARP to work and establishes a baseline path.
        # The intelligent rerouting will only happen in response to real congestion.

    def add_flow(self, datapath, priority, match, actions):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=datapath, priority=priority,
                                match=match, instructions=inst)
        datapath.send_msg(mod)
        
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        dpid = datapath.id
        in_port = msg.match['in_port']
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        dst = eth.dst
        src = eth.src
        
        self.mac_to_port[dpid][src] = in_port
        out_port = self.mac_to_port[dpid].get(dst, datapath.ofproto.OFPP_FLOOD)
        actions = [datapath.ofproto_parser.OFPActionOutput(out_port)]

        if out_port != datapath.ofproto.OFPP_FLOOD:
            match = datapath.ofproto_parser.OFPMatch(in_port=in_port, eth_dst=dst)
            self.add_flow(datapath, 1, match, actions) # Low priority flow for L2 learning

        out = datapath.ofproto_parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id,
                                                   in_port=in_port, actions=actions, data=msg.data)
        datapath.send_msg(out)

    def _monitor(self):
        while True:
            # Only start monitoring if switch s1 is connected
            if self.monitored_dpid in self.datapaths:
                self._request_stats(self.datapaths[self.monitored_dpid])
            from ryu.lib import hub
            hub.sleep(5)

    def _request_stats(self, datapath):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        req = parser.OFPPortStatsRequest(datapath, 0, ofproto.OFPP_ANY)
        datapath.send_msg(req)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply_handler(self, ev):
        body = ev.msg.body
        dpid = ev.msg.datapath.id

        for stat in body:
            if dpid == self.monitored_dpid and stat.port_no == self.path_a_port:
                key = (dpid, stat.port_no)
                if key in self.stats:
                    prev_bytes = self.stats[key]['tx_bytes']
                    if prev_bytes == 0:
                        self.stats[key] = {'tx_bytes': stat.tx_bytes, 'time': time.time()}
                        return

                    prev_time = self.stats[key]['time']
                    delta_bytes = stat.tx_bytes - prev_bytes
                    delta_time = time.time() - prev_time
                    
                    if delta_time > 0:
                        bandwidth_mbps = (delta_bytes * 8) / (delta_time * 1000000)
                        self.logger.info("Current Bandwidth on Path A: %.2f Mbps", bandwidth_mbps)
                        self._update_automaton_state(bandwidth_mbps)
                
                self.stats[key] = {'tx_bytes': stat.tx_bytes, 'time': time.time()}

    def _update_automaton_state(self, current_bandwidth):
        CONGESTION_THRESHOLD = 6.0
        NORMAL_THRESHOLD = 10.0
        
        if self.automaton_state == "NORMAL" and current_bandwidth < CONGESTION_THRESHOLD:
            self.automaton_state = "CONGESTED"
            self.logger.warning("STATE CHANGE: NORMAL -> CONGESTED (Bandwidth: %.2f Mbps)", current_bandwidth)
            self.logger.info(">>> Rerouting traffic to Path B (Port %d)", self.path_b_port)
            self._reroute_traffic(self.path_b_port)
            
        elif self.automaton_state == "CONGESTED" and current_bandwidth > NORMAL_THRESHOLD:
            self.automaton_state = "NORMAL"
            self.logger.info("STATE CHANGE: CONGESTED -> NORMAL (Bandwidth: %.2f Mbps)", current_bandwidth)
            self.logger.info(">>> Restoring traffic to Path A (Port %d)", self.path_a_port)
            self._reroute_traffic(self.path_a_port)

    def _reroute_traffic(self, destination_port):
        datapath = self.datapaths.get(self.monitored_dpid)
        if datapath is None: return

        parser = datapath.ofproto_parser
        
        match = parser.OFPMatch(in_port=self.host_entry_port, eth_type=ether_types.ETH_TYPE_IP, 
                                ipv4_src='10.0.0.1', ipv4_dst='10.0.0.2')
        actions = [parser.OFPActionOutput(destination_port)]
        self.add_flow(datapath, 100, match, actions) # High priority
        
        match = parser.OFPMatch(in_port=destination_port, eth_type=ether_types.ETH_TYPE_IP, 
                                ipv4_src='10.0.0.2', ipv4_dst='10.0.0.1')
        actions = [parser.OFPActionOutput(self.host_entry_port)]
        self.add_flow(datapath, 100, match, actions) # High priority
