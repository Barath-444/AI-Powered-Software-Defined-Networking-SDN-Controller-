import time
import random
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
        self.datapaths = {}
        self.mac_to_port = {}
        self.monitor_thread = spawn(self._monitor)
        self.stats = {}
        
        self.s1_dpid = 1
        
        self.q_table = {'NORMAL': {'PATH_A': 0.0, 'PATH_B': 0.0}, 'CONGESTED': {'PATH_A': 0.0, 'PATH_B': 0.0}}
        self.alpha, self.gamma, self.epsilon = 0.1, 0.9, 0.2
        self.last_state, self.last_action = 'NORMAL', 'PATH_A'

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        self.mac_to_port.setdefault(datapath.id, {})
        self.add_flow(datapath, 0, datapath.ofproto_parser.OFPMatch(), 
                      [datapath.ofproto_parser.OFPActionOutput(datapath.ofproto.OFPP_CONTROLLER, datapath.ofproto.OFPCML_NO_BUFFER)])
        self.logger.info("Switch %s connected.", datapath.id)

    def add_flow(self, datapath, priority, match, actions):
        ofproto, parser = datapath.ofproto, datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=datapath, priority=priority, match=match, instructions=inst)
        datapath.send_msg(mod)

    # --- NEW: Function to delete old high-priority flows ---
    def delete_flows(self, datapath):
        ofproto, parser = datapath.ofproto, datapath.ofproto_parser
        match = parser.OFPMatch(eth_type=0x0800, ipv4_src='10.0.0.1', ipv4_dst='10.0.0.2')
        mod = parser.OFPFlowMod(datapath=datapath, command=ofproto.OFPFC_DELETE, 
                                priority=100, out_port=ofproto.OFPP_ANY, out_group=ofproto.OFPG_ANY, match=match)
        datapath.send_msg(mod)
        match = parser.OFPMatch(eth_type=0x0800, ipv4_src='10.0.0.2', ipv4_dst='10.0.0.1')
        mod = parser.OFPFlowMod(datapath=datapath, command=ofproto.OFPFC_DELETE, 
                                priority=100, out_port=ofproto.OFPP_ANY, out_group=ofproto.OFPG_ANY, match=match)
        datapath.send_msg(mod)
        
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath, in_port = msg.datapath, msg.match['in_port']
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]
        if eth.ethertype == ether_types.ETH_TYPE_LLDP: return
        
        dpid, src, dst = datapath.id, eth.src, eth.dst
        self.mac_to_port[dpid][src] = in_port
        out_port = self.mac_to_port[dpid].get(dst, datapath.ofproto.OFPP_FLOOD)
        actions = [datapath.ofproto_parser.OFPActionOutput(out_port)]

        if out_port != datapath.ofproto.OFPP_FLOOD:
            self.add_flow(datapath, 1, datapath.ofproto_parser.OFPMatch(in_port=in_port, eth_dst=dst), actions)
        
        out = datapath.ofproto_parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id, in_port=in_port, actions=actions, data=msg.data)
        datapath.send_msg(out)

    def _monitor(self):
        while True:
            if self.s1_dpid in self.datapaths: self._request_stats(self.datapaths[self.s1_dpid])
            from ryu.lib import hub
            hub.sleep(5)

    def _request_stats(self, datapath):
        datapath.send_msg(datapath.ofproto_parser.OFPPortStatsRequest(datapath, 0, 2)) # Port 2 is Path A

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply_handler(self, ev):
        for stat in ev.msg.body:
            if ev.msg.datapath.id == self.s1_dpid and stat.port_no == 2:
                key = (ev.msg.datapath.id, stat.port_no)
                if key in self.stats and self.stats[key]['tx_bytes'] > 0:
                    delta_bytes = stat.tx_bytes - self.stats[key]['tx_bytes']
                    delta_time = time.time() - self.stats[key]['time']
                    if delta_time > 0:
                        bw = (delta_bytes * 8) / (delta_time * 1000000)
                        self.logger.info("Current Bandwidth on Path A: %.2f Mbps", bw)
                        if bw > 0.5: self._ai_decision_logic(bw)
                self.stats[key] = {'tx_bytes': stat.tx_bytes, 'time': time.time()}

    def _ai_decision_logic(self, bandwidth):
        state = "CONGESTED" if bandwidth < 6.0 else "NORMAL"
        reward = 1 if bandwidth > 7.0 else -1
        self._update_q_table(self.last_state, self.last_action, reward, state)
        action = self._choose_action(state)
        self.logger.warning("AI Decision for state '%s': %s", state, action)
        if action != self.last_action: self._set_path(action)
        self.last_state, self.last_action = state, action

    def _choose_action(self, state):
        return random.choice(list(self.q_table[state].keys())) if random.uniform(0, 1) < self.epsilon else max(self.q_table[state], key=self.q_table[state].get)

    def _update_q_table(self, s, a, r, s_next):
        new_q = self.q_table[s][a] + self.alpha * (r + self.gamma * max(self.q_table[s_next].values()) - self.q_table[s][a])
        self.q_table[s][a] = new_q
        self.logger.info("Q-Table Updated: Q(%s, %s) = %.2f", s, a, new_q)
    
    def _set_path(self, path_action):
        self.logger.info("Programming full path for action: %s", path_action)
        switches = {dpid: self.datapaths.get(dpid) for dpid in [1, 2, 3, 4]}
        if any(s is None for s in switches.values()):
            self.logger.error("One or more switches are not connected.")
            return

        # --- UPDATED: Delete old flows on ALL switches before adding new ones ---
        for dp in switches.values():
            self.delete_flows(dp)
            
        h1_ip, h2_ip = '10.0.0.1', '10.0.0.2'
        p = {dpid: s.ofproto_parser for dpid, s in switches.items()}

        if path_action == 'PATH_B':
            # Path B: h1 -> s1(3) -> s3(2) -> s4(2) -> h2
            self.add_flow(switches[1], 100, p[1].OFPMatch(in_port=1, eth_type=0x0800, ipv4_dst=h2_ip), [p[1].OFPActionOutput(3)])
            self.add_flow(switches[3], 100, p[3].OFPMatch(in_port=1, eth_type=0x0800, ipv4_dst=h2_ip), [p[3].OFPActionOutput(2)])
            self.add_flow(switches[4], 100, p[4].OFPMatch(in_port=1, eth_type=0x0800, ipv4_dst=h2_ip), [p[4].OFPActionOutput(2)])
            # Reverse
            self.add_flow(switches[4], 100, p[4].OFPMatch(in_port=2, eth_type=0x0800, ipv4_dst=h1_ip), [p[4].OFPActionOutput(1)])
            self.add_flow(switches[3], 100, p[3].OFPMatch(in_port=2, eth_type=0x0800, ipv4_dst=h1_ip), [p[3].OFPActionOutput(1)])
            self.add_flow(switches[1], 100, p[1].OFPMatch(in_port=3, eth_type=0x0800, ipv4_dst=h1_ip), [p[1].OFPActionOutput(1)])
        else: # PATH_A
            # Path A: h1 -> s1(2) -> s2(2) -> h2
            self.add_flow(switches[1], 100, p[1].OFPMatch(in_port=1, eth_type=0x0800, ipv4_dst=h2_ip), [p[1].OFPActionOutput(2)])
            self.add_flow(switches[2], 100, p[2].OFPMatch(in_port=1, eth_type=0x0800, ipv4_dst=h2_ip), [p[2].OFPActionOutput(2)])
            # Reverse
            self.add_flow(switches[2], 100, p[2].OFPMatch(in_port=2, eth_type=0x0800, ipv4_dst=h1_ip), [p[2].OFPActionOutput(1)])
            self.add_flow(switches[1], 100, p[1].OFPMatch(in_port=2, eth_type=0x0800, ipv4_dst=h1_ip), [p[1].OFPActionOutput(1)])