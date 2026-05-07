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
        self.mac_to_port = {}
        self.datapaths = {}
        self.monitor_thread = spawn(self._monitor)
        self.stats = {}
        self.monitored_dpid = 1
        self.path_a_port = 2
        self.path_b_port = 3
        self.host_entry_port = 1
        
        # --- AI Q-LEARNING PARAMETERS ---
        self.q_table = {'NORMAL': {'STAY_A': 0.0, 'SWITCH_B': 0.0}, 'CONGESTED': {'STAY_A': 0.0, 'SWITCH_B': 0.0}}
        self.alpha, self.gamma, self.epsilon = 0.1, 0.9, 0.2
        self.last_state, self.last_action = 'NORMAL', 'STAY_A'

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        self.mac_to_port.setdefault(datapath.id, {})
        parser = datapath.ofproto_parser
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(datapath.ofproto.OFPP_CONTROLLER, datapath.ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)
        self.logger.info("Switch %s connected.", datapath.id)

    def add_flow(self, datapath, priority, match, actions):
        inst = [datapath.ofproto_parser.OFPInstructionActions(datapath.ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = datapath.ofproto_parser.OFPFlowMod(datapath=datapath, priority=priority, match=match, instructions=inst)
        datapath.send_msg(mod)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        in_port = msg.match['in_port']
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]
        if eth.ethertype == ether_types.ETH_TYPE_LLDP: return
        dpid = datapath.id
        src, dst = eth.src, eth.dst
        self.mac_to_port[dpid][src] = in_port
        out_port = self.mac_to_port[dpid].get(dst, datapath.ofproto.OFPP_FLOOD)
        actions = [datapath.ofproto_parser.OFPActionOutput(out_port)]
        if out_port != datapath.ofproto.OFPP_FLOOD:
            match = datapath.ofproto_parser.OFPMatch(in_port=in_port, eth_dst=dst, eth_src=src)
            self.add_flow(datapath, 1, match, actions)
        out = datapath.ofproto_parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id, in_port=in_port, actions=actions, data=msg.data)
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
                    delta_bytes = stat.tx_bytes - self.stats[key]['tx_bytes']
                    delta_time = time.time() - self.stats[key]['time']
                    if delta_time > 0:
                        bw = (delta_bytes * 8) / (delta_time * 1000000)
                        self.logger.info("Current Bandwidth on Path A: %.2f Mbps", bw)
                        IDLE_THRESHOLD = 0.5
                        if bw > IDLE_THRESHOLD:
                            # AI LOGIC TRIGGER
                            self._ai_decision_logic(bw)
                self.stats[key] = {'tx_bytes': stat.tx_bytes, 'time': time.time()}

    # --- FINAL STEP: AI Q-LEARNING LOGIC ---
    def _ai_decision_logic(self, bandwidth):
        state = "CONGESTED" if bandwidth < 6.0 else "NORMAL"
        reward = 1 if bandwidth > 7.0 else -1 # Simple reward: +1 for good state, -1 for bad
        
        self._update_q_table(self.last_state, self.last_action, reward, state)
        action = self._choose_action(state)
        self.logger.warning("AI Decision for state '%s': %s", state, action)

        if action == 'SWITCH_B':
            self._reroute_traffic(self.path_b_port)
        else: # STAY_A
            self._reroute_traffic(self.path_a_port)
        
        self.last_state, self.last_action = state, action

    def _choose_action(self, state):
        if random.uniform(0, 1) < self.epsilon:
            return random.choice(list(self.q_table[state].keys())) # Explore
        else:
            return max(self.q_table[state], key=self.q_table[state].get) # Exploit

    def _update_q_table(self, s, a, r, s_next):
        old_q = self.q_table[s][a]
        next_max = max(self.q_table[s_next].values())
        new_q = old_q + self.alpha * (r + self.gamma * next_max - old_q)
        self.q_table[s][a] = new_q
        self.logger.info("Q-Table Updated: Q(%s, %s) = %.2f", s, a, new_q)
    
    def _reroute_traffic(self, port):
        dp = self.datapaths.get(self.monitored_dpid)
        if dp is None: return
        p = dp.ofproto_parser
        match1 = p.OFPMatch(in_port=self.host_entry_port, eth_type=0x0800, ipv4_src='10.0.0.1', ipv4_dst='10.0.0.2')
        self.add_flow(dp, 100, match1, [p.OFPActionOutput(port)])
        match2 = p.OFPMatch(in_port=port, eth_type=0x0800, ipv4_src='10.0.0.2', ipv4_dst='10.0.0.1')
        self.add_flow(dp, 100, match2, [p.OFPActionOutput(self.host_entry_port)])