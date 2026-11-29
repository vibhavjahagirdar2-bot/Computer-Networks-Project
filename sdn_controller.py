#!/usr/bin/env python3
"""Ryu OpenFlow 1.3 controller for the 4-host primary/backup Mininet topology."""
import csv
import os
import time
from pathlib import Path

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, DEAD_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp, ipv4

HOST_PORTS = {
    1: {'10.0.0.1': 1, '10.0.0.3': 4},
    2: {'10.0.0.2': 1, '10.0.0.4': 4},
}
HOST_IPS = ['10.0.0.1', '10.0.0.2', '10.0.0.3', '10.0.0.4']
COOKIE = 0xD2020001

class PacketLossSDNController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]



    def __init__(self, *args, **kwargs):
        super(PacketLossSDNController, self).__init__(*args, **kwargs)
        self.switches = {}
        self.primary_ports_up = {(1, 2): True, (2, 2): True}
        self.backup_active = False
        self.event_path = Path(os.environ.get('DEMO2_CONTROLLER_EVENTS', '/home/vboxuser/project/results/controller_events.csv'))
        self.event_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.event_path.exists() or self.event_path.stat().st_size == 0:
            with self.event_path.open('w', newline='') as f:
                csv.writer(f).writerow(['timestamp_unix', 'event', 'details'])
        self._log_event('controller_start', 'controller initialized; primary route selected')
        self.logger.info('PacketLossSDNController started; primary path s1-s2 active')

    def _log_event(self, event, details=''):
        ts = time.time()
        with self.event_path.open('a', newline='') as f:
            csv.writer(f).writerow([f'{ts:.9f}', event, details])
            f.flush()
        return ts

    def _send_flow(self, dp, match, actions, priority=20, idle_timeout=0, hard_timeout=0, cookie=COOKIE):
        ofp = dp.ofproto
        parser = dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=dp, cookie=cookie, priority=priority,
                               match=match, instructions=inst,
                               idle_timeout=idle_timeout, hard_timeout=hard_timeout)
        dp.send_msg(mod)

    def _delete_project_flows(self, dp):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        mod = parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE,
            cookie=COOKIE, cookie_mask=0xffffffffffffffff,
            table_id=ofp.OFPTT_ALL, out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY,
            match=parser.OFPMatch())
        dp.send_msg(mod)

    def _route_port(self, dpid, dst_ip):
        # Hosts on s1/s2 use local ports; inter-switch forwarding depends on active route.
        if dpid == 1:
            if dst_ip in HOST_PORTS[1]:
                return HOST_PORTS[1][dst_ip]
            return 3 if self.backup_active else 2
        if dpid == 2:
            if dst_ip in HOST_PORTS[2]:
                return HOST_PORTS[2][dst_ip]
            return 3 if self.backup_active else 2
        if dpid == 3:
            # Traffic from s1 toward servers exits to s2; reverse toward clients exits to s1.
            if dst_ip in ('10.0.0.2', '10.0.0.4'):
                return 2
            if dst_ip in ('10.0.0.1', '10.0.0.3'):
                return 1
        return None

    def _install_all_routes(self, announce=False):
        for dpid, dp in list(self.switches.items()):
            self._delete_project_flows(dp)
            parser, ofp = dp.ofproto_parser, dp.ofproto
            for dst in HOST_IPS:
                out_port = self._route_port(dpid, dst)
                if out_port is None:
                    continue
                match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst)
                actions = [parser.OFPActionOutput(out_port)]
                self._send_flow(dp, match, actions, priority=30)
            # Unknown traffic goes to controller. ARP is handled path-aware below.
            match = parser.OFPMatch()
            actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
            self._send_flow(dp, match, actions, priority=0, cookie=COOKIE)
        if announce:
            self.logger.info('Forwarding rules installed; active path=%s', 'ALTERNATE' if self.backup_active else 'PRIMARY')

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features(self, ev):
        dp = ev.msg.datapath
        self.switches[dp.id] = dp
        self.logger.info('Switch connected: s%s (dpid=%s)', dp.id, dp.id)
        self._install_all_routes(announce=True)

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def switch_state_change(self, ev):
        dp = ev.datapath
        if ev.state == DEAD_DISPATCHER:
            self.switches.pop(dp.id, None)
            self.logger.warning('Switch disconnected: s%s', dp.id)

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status(self, ev):
        msg = ev.msg
        dp = msg.datapath
        port_no = msg.desc.port_no
        # Only monitor the direct s1-s2 link: s1 port 2 and s2 port 2.
        key = (dp.id, port_no)
        if key not in self.primary_ports_up:
            return
        ofp = dp.ofproto
        down = bool(msg.desc.state & ofp.OFPPS_LINK_DOWN)
        previous = self.primary_ports_up[key]
        self.primary_ports_up[key] = not down
        if previous == (not down):
            return
        if down:
            self._log_event('primary_link_down_detected', f'switch={dp.id},port={port_no}')
            self.logger.warning('PRIMARY LINK DOWN reported by s%s port %s', dp.id, port_no)
        else:
            self._log_event('primary_link_port_up', f'switch={dp.id},port={port_no}')
            self.logger.info('Primary link port UP reported by s%s port %s', dp.id, port_no)
        backup_needed = not all(self.primary_ports_up.values())
        if backup_needed and not self.backup_active:
            self.backup_active = True
            self._install_all_routes()
            ts = self._log_event('backup_activated', 'alternate route s1-s3-s2 installed')
            self.logger.warning('ALTERNATE PATH ACTIVATED at %.6f', ts)
        elif (not backup_needed) and self.backup_active:
            self.backup_active = False
            self._install_all_routes()
            ts = self._log_event('primary_restored', 'primary route s1-s2 reinstalled')
            self.logger.info('PRIMARY PATH RESTORED at %.6f', ts)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in(self, ev):
        msg = ev.msg
        dp = msg.datapath
        in_port = msg.match.get('in_port')
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None:
            return
        # ARP requests/replies are forwarded toward the requested/target IP using the current route.
        arp_pkt = pkt.get_protocol(arp.arp)
        if arp_pkt:
            dst_ip = arp_pkt.dst_ip
            out_port = self._route_port(dp.id, dst_ip)
            if out_port is None or out_port == in_port:
                # For unresolved/non-project ARP, avoid flooding the triangle and creating loops.
                return
            actions = [dp.ofproto_parser.OFPActionOutput(out_port)]
            out = dp.ofproto_parser.OFPPacketOut(datapath=dp, buffer_id=dp.ofproto.OFP_NO_BUFFER,
                in_port=in_port, actions=actions, data=msg.data)
            dp.send_msg(out)
            return
        # IPv4 packets not yet covered by a flow: install destination forwarding rule and send this packet.
        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt:
            out_port = self._route_port(dp.id, ip_pkt.dst)
            if out_port is None or out_port == in_port:
                return
            actions = [dp.ofproto_parser.OFPActionOutput(out_port)]
            match = dp.ofproto_parser.OFPMatch(eth_type=0x0800, ipv4_dst=ip_pkt.dst)
            self._send_flow(dp, match, actions, priority=30)
            out = dp.ofproto_parser.OFPPacketOut(datapath=dp, buffer_id=dp.ofproto.OFP_NO_BUFFER,
                in_port=in_port, actions=actions, data=msg.data)
            dp.send_msg(out)
