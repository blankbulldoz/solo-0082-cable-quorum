from ipaddress import ip_address
import re

from .ports import SIDES
from .values import InputError, choice, number, token, unique


def address(value):
    try:
        if not isinstance(value, str) or '%' in value:
            raise ValueError
        return str(ip_address(value))
    except ValueError as exc:
        raise InputError('流地址应为 IPv4 或 IPv6 地址') from exc


def mac(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}', value, re.ASCII):
        raise InputError('流的 MAC 地址无效')
    return value.lower()


def normalize(data, horizon):
    flows = []
    for r in data:
        start = number(r.get('start'), '流起点', high=horizon - 1)
        end = number(r.get('end'), '流终点', low=start + 1, high=horizon)
        src, dst = address(r.get('src')), address(r.get('dst'))
        if ip_address(src).version != ip_address(dst).version:
            raise InputError('流源和目的地址族应相同')
        flows.append({
            'id': token(r.get('id'), '流标识'), 'side': choice(r.get('side'), '发送端', SIDES),
            'start': start, 'end': end, 'rate': number(r.get('rate'), '流量', low=1, high=800_000),
            'src_mac': mac(r.get('src_mac')), 'dst_mac': mac(r.get('dst_mac')), 'src': src, 'dst': dst,
            'protocol': choice(r.get('protocol'), '传输协议', ('tcp', 'udp')),
            'sport': number(r.get('sport'), '源端口', high=65535),
            'dport': number(r.get('dport'), '目的端口', high=65535),
        })
    return unique(flows, lambda row: row['id'], '流')
