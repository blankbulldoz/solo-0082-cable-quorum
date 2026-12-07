import re


class InputError(ValueError):
    pass


def obj(value, name):
    if not isinstance(value, dict):
        raise InputError(f'{name} 应为对象')
    return value


def rows(value, name, limit=400):
    if not isinstance(value, list) or len(value) > limit:
        raise InputError(f'{name} 应为数组，最多 {limit} 项')
    return [obj(row, name) for row in value]


def number(value, name, low=0, high=1_000_000_000):
    if type(value) is not int or not low <= value <= high:
        raise InputError(f'{name} 应为 {low} 到 {high} 的整数')
    return value


def flag(value, name):
    if type(value) is not bool:
        raise InputError(f'{name} 应为布尔值')
    return value


def token(value, name):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,39}', value):
        raise InputError(f'{name} 应为至多 40 个字符的标识')
    return value


def choice(value, name, options):
    if value not in options:
        raise InputError(f'{name} 的取值无效')
    return value


def unique(items, key, name):
    keys = [key(item) for item in items]
    if len(keys) != len(set(keys)):
        raise InputError(f'{name} 存在重复标识')
    return sorted(items, key=key)
