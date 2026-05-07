# Simplified automata controller (no RL yet)
def apply_action(self, state):
    """
    Install flows based on automata state.
    - If NORMAL, use PATH_A (s1->s2->h2)
    - If CONGESTED, use PATH_B (s1->s3->s4->h2)
    """
    for dp in self.datapaths.values():
        parser = dp.ofproto_parser
        ofp = dp.ofproto

        if state == "NORMAL":
            # PATH_A
            if dp.id == 1:
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.1",
                                              ipv4_dst="10.0.0.2"),
                              [parser.OFPActionOutput(2)])
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.2",
                                              ipv4_dst="10.0.0.1"),
                              [parser.OFPActionOutput(1)])
            if dp.id == 2:
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.2"),
                              [parser.OFPActionOutput(2)])
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.2",
                                              ipv4_dst="10.0.0.1"),
                              [parser.OFPActionOutput(1)])

        elif state == "CONGESTED":
            # PATH_B
            if dp.id == 1:
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.1",
                                              ipv4_dst="10.0.0.2"),
                              [parser.OFPActionOutput(3)])
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.2",
                                              ipv4_dst="10.0.0.1"),
                              [parser.OFPActionOutput(1)])
            if dp.id == 3:
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.2"),
                              [parser.OFPActionOutput(2)])
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.2",
                                              ipv4_dst="10.0.0.1"),
                              [parser.OFPActionOutput(1)])
            if dp.id == 4:
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800, ipv4_dst="10.0.0.2"),
                              [parser.OFPActionOutput(2)])
                self.add_flow(dp, 200,
                              parser.OFPMatch(eth_type=0x0800,
                                              ipv4_src="10.0.0.2",
                                              ipv4_dst="10.0.0.1"),
                              [parser.OFPActionOutput(1)])
