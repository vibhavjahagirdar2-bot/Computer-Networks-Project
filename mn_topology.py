#!/usr/bin/env python3
from mininet.topo import Topo

class PacketLossTopo(Topo):
    def build(self):
        h1 = self.addHost('h1', ip='10.0.0.1/24')  # client 1
        h2 = self.addHost('h2', ip='10.0.0.2/24')  # server 1
        h3 = self.addHost('h3', ip='10.0.0.3/24')  # client 2
        h4 = self.addHost('h4', ip='10.0.0.4/24')  # server 2

        s1 = self.addSwitch('s1', dpid='0000000000000001')
        s2 = self.addSwitch('s2', dpid='0000000000000002')
        s3 = self.addSwitch('s3', dpid='0000000000000003')

        # s1 ports: h1=1, primary-to-s2=2, backup-to-s3=3, h3=4
        self.addLink(h1, s1, port2=1)
        self.addLink(s1, s2, port1=2, port2=2)
        self.addLink(s1, s3, port1=3, port2=1)
        self.addLink(h3, s1, port2=4)

        # s2 ports: h2=1, primary-to-s1=2, backup-to-s3=3, h4=4
        self.addLink(s2, h2, port1=1)
        self.addLink(s3, s2, port1=2, port2=3)
        self.addLink(s2, h4, port1=4)

# Mininet custom-topology registry
topos = {'backup': (lambda: PacketLossTopo())}
