# -*- coding: utf-8 -*-
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import MAIN_DISPATCHER, CONFIG_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp
from ryu.lib import hub
from ryu.app.wsgi import ControllerBase, WSGIApplication, route
from webob import Response
import json
import random

class AIController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {'wsgi': WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(AIController, self).__init__(*args, **kwargs)
        self.datapaths = {}
        self.mac_to_port = {}
        self.q_table = {}
        self.alpha = 0.5       # learning rate
        self.gamma = 0.9       # discount factor
        self.epsilon = 0.2     # exploration rate
        self.prev_bytes = {}   # track last byte count
        self.poll_interval = 5
        self.s1_dpid = 1       # switch 1 is main ingress
        
        # State tracking for API
        self.current_bw = 0.0
        self.current_state = "UNKNOWN"
        self.current_action = "UNKNOWN"
        self.current_reward = 0
        
        # WSGI setup
        wsgi = kwargs['wsgi']
        wsgi.register(AIAPIController, {'ai_app': self})

        hub.spawn(self._monitor)

    # Handle new switch connection
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        dp = ev.msg.datapath
        self.datapaths[dp.id] = dp
        self.logger.info("Switch connected: %s", dp.id)

        parser = dp.ofproto_parser
        ofp = dp.ofproto
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER)]
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=dp, priority=0, match=match, instructions=inst)
        dp.send_msg(mod)

    # Monitor stats every 5s
    def _monitor(self):
        while True:
            for dp in self.datapaths.values():
                req = dp.ofproto_parser.OFPPortStatsRequest(dp, 0, dp.ofproto.OFPP_ANY)
                dp.send_msg(req)
            hub.sleep(self.poll_interval)

    # Process port stats
    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def port_stats_reply(self, ev):
        dp = ev.msg.datapath
        dpid = dp.id

        # only measure bandwidth on s1 -> s2 (port 2)
        target_port_for_s1 = 2
        if dpid != self.s1_dpid:
            return

        tx_bytes = 0
        for stat in ev.msg.body:
            if stat.port_no == target_port_for_s1:
                tx_bytes = stat.tx_bytes
                break

        prev = self.prev_bytes.get(dpid, 0)
        bw_mbps = 0.0
        if tx_bytes >= prev:
            bw_mbps = (tx_bytes - prev) * 8.0 / (self.poll_interval * 1e6)
        self.prev_bytes[dpid] = tx_bytes

        # Automata logic
        state = "CONGESTED" if bw_mbps < 5.0 else "NORMAL"
        action = self.choose_action(state)
        self.apply_action(action)
        reward = 1 if bw_mbps >= 5.0 else -1
        self.update_q(state, action, reward)

        # Update current stats for API
        self.current_bw = bw_mbps
        self.current_state = state
        self.current_action = action
        self.current_reward = reward

        self.logger.info("S1->S2 BW=%.2f Mbps | State=%s | Action=%s | Reward=%d",
                         bw_mbps, state, action, reward)

    # Q-learning choose action
    def choose_action(self, state):
        if state not in self.q_table:
            self.q_table[state] = {"PATH_A": 0, "PATH_B": 0}
        if random.random() < self.epsilon:
            return random.choice(["PATH_A", "PATH_B"])
        return max(self.q_table[state], key=self.q_table[state].get)

    # Q-learning update
    def update_q(self, state, action, reward):
        q_val = self.q_table[state][action]
        self.q_table[state][action] = q_val + self.alpha * (
            reward + self.gamma * max(self.q_table[state].values()) - q_val
        )

        # Install flows based on chosen action
    def apply_action(self, action):
        for dp in self.datapaths.values():
            parser = dp.ofproto_parser
            ofp = dp.ofproto

            # ---------------- PATH A ----------------
            if action == "PATH_A":
                # s1: h1->h2 forward via port2 (to s2), reverse via port1
                if dp.id == 1:  # s1
                    match_fwd = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.1",
                                                ipv4_dst="10.0.0.2")
                    self.add_flow(dp, 200, match_fwd, [parser.OFPActionOutput(2)])
                    match_rev = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.2",
                                                ipv4_dst="10.0.0.1")
                    self.add_flow(dp, 200, match_rev, [parser.OFPActionOutput(1)])
                    self.logger.info("s1: PATH_A flows installed")

                # s2: forward to h2 via port2, reverse back to s1 via port1
                if dp.id == 2:  # s2
                    match_fwd = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_dst="10.0.0.2")
                    self.add_flow(dp, 200, match_fwd, [parser.OFPActionOutput(2)])
                    match_rev = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.2",
                                                ipv4_dst="10.0.0.1")
                    self.add_flow(dp, 200, match_rev, [parser.OFPActionOutput(1)])
                    self.logger.info("s2: PATH_A flows installed")

            # ---------------- PATH B ----------------
            if action == "PATH_B":
                # s1: h1->h2 forward via port3 (to s3), reverse via port1
                if dp.id == 1:  # s1
                    match_fwd = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.1",
                                                ipv4_dst="10.0.0.2")
                    self.add_flow(dp, 200, match_fwd, [parser.OFPActionOutput(3)])
                    match_rev = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.2",
                                                ipv4_dst="10.0.0.1")
                    self.add_flow(dp, 200, match_rev, [parser.OFPActionOutput(1)])
                    self.logger.info("s1: PATH_B flows installed")

                # s3: forward to s4 via port2, reverse back to s1 via port1
                if dp.id == 3:  # s3
                    match_fwd = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_dst="10.0.0.2")
                    self.add_flow(dp, 200, match_fwd, [parser.OFPActionOutput(2)])
                    match_rev = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.2",
                                                ipv4_dst="10.0.0.1")
                    self.add_flow(dp, 200, match_rev, [parser.OFPActionOutput(1)])
                    self.logger.info("s3: PATH_B flows installed")

                # s4: forward to h2 via port2, reverse back to s3 via port1
                if dp.id == 4:  # s4
                    match_fwd = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_dst="10.0.0.2")
                    self.add_flow(dp, 200, match_fwd, [parser.OFPActionOutput(2)])
                    match_rev = parser.OFPMatch(eth_type=0x0800,
                                                ipv4_src="10.0.0.2",
                                                ipv4_dst="10.0.0.1")
                    self.add_flow(dp, 200, match_rev, [parser.OFPActionOutput(1)])
                    self.logger.info("s4: PATH_B flows installed")


    # Helper to install flow
    def add_flow(self, dp, prio, match, actions):
        inst = [dp.ofproto_parser.OFPInstructionActions(dp.ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = dp.ofproto_parser.OFPFlowMod(datapath=dp, priority=prio,
                                           match=match, instructions=inst)
        dp.send_msg(mod)


class AIAPIController(ControllerBase):
    def __init__(self, req, link, data, **config):
        super(AIAPIController, self).__init__(req, link, data, **config)
        self.ai_app = data['ai_app']

    @route('ai_app', '/api/stats', methods=['GET'])
    def get_stats(self, req, **kwargs):
        stats = {
            'bw_mbps': self.ai_app.current_bw,
            'state': self.ai_app.current_state,
            'action': self.ai_app.current_action,
            'reward': self.ai_app.current_reward,
            'q_table': self.ai_app.q_table
        }
        body = json.dumps(stats)
        res = Response(content_type='application/json', body=body)
        res.headers['Access-Control-Allow-Origin'] = '*'
        return res

