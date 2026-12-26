# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json


class InputError(ValueError):
    pass


def canonical(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise InputError('作品接口只接受有限、可编码的 JSON。') from None


def object_fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) or set(value) - set(required) - set(optional):
        raise InputError('作品接口字段缺失或含未知字段。')


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _strict_equal(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all((_strict_equal(a[k], b[k]) for k in a))
    if isinstance(a, list):
        return len(a) == len(b) and all((_strict_equal(x, y) for x, y in zip(a, b)))
    return a == b


