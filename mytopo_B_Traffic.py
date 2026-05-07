from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController
# CHANGE 1: Import the correct, modern switch class
from mininet.node import OVSKernelSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel

class MyTopo(Topo):
    def build(self):
        # Hosts
        h1 = self.addHost('h1', ip='10.0.0.1/24')
        h2 = self.addHost('h2', ip='10.0.0.2/24')

        # Switches
        # CHANGE 2: Specify the switch type and protocol for each switch
        # This ensures they are created as OVS bridges that Ryu can control.
        s1 = self.addSwitch('s1', cls=OVSKernelSwitch, protocols='OpenFlow13')
        s2 = self.addSwitch('s2', cls=OVSKernelSwitch, protocols='OpenFlow13') # Path A
        s3 = self.addSwitch('s3', cls=OVSKernelSwitch, protocols='OpenFlow13') # Path B
        s4 = self.addSwitch('s4', cls=OVSKernelSwitch, protocols='OpenFlow13') # Path B

        # Path A: h1 - s1 - s2 - h2 (congested link, 5 Mbps)
        self.addLink(h1, s1)
        self.addLink(s1, s2)  #limit parameter 
        self.addLink(s2, h2)

        # Path B: h1 - s1 - s3 - s4 - h2 (no bandwidth limit)
        self.addLink(s1, s3, bw=5) # limit to 5 Mbps
        self.addLink(s3, s4)
        self.addLink(s4, h2)

def run():
    topo = MyTopo()
    net = Mininet(
        topo=topo,
        controller=None,        # We're adding a remote controller
        link=TCLink             # Enable bandwidth control
        # The switch type is now defined within the topo, so we don't need it here
    )

    # Add Remote Controller (Ryu on 127.0.0.1:6653)
    c0 = net.addController(
        'c0',
        controller=RemoteController,
        ip='127.0.0.1',
        port=6653
    )

    net.start()
    print("*** Running ping test to establish ARP entries...")
    # A brief pause and ping can help ensure all devices are ready
    net.pingAll(timeout=1)
    print("*** Starting Mininet CLI...")
    CLI(net)   # open Mininet CLI for manual tests
    net.stop()

if __name__ == '__main__':
    setLogLevel('info')
    run()
