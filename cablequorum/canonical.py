from hashlib import sha256
import json


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def identifier(value):
    return sha256(encode(value).encode('utf-8')).hexdigest()
