from hashlib import blake2b

FIELDS = {
    'l2': ('src_mac', 'dst_mac'),
    'l3': ('src', 'dst'),
    'l4': ('src', 'dst', 'protocol', 'sport', 'dport'),
}


def bucket(flow, mode, count):
    key = '\0'.join(str(flow[name]) for name in FIELDS[mode]).encode('ascii')
    digest = blake2b(key, digest_size=8, person=b'CableQuorum-v1').digest()
    return int.from_bytes(digest, 'big') % count
