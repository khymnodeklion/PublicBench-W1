"""难题样题共用：读答卷、比数字（和原判卷一样）。"""
from decimal import Decimal
from fractions import Fraction
import re
import json

def no_duplicates(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('同一对象里出现重复键')
    return row


def read(text):
    if not isinstance(text, str) or len(text) > 100000:
        return ({}, False)
    decoder = json.JSONDecoder(object_pairs_hook=no_duplicates, parse_float=Decimal, parse_constant=lambda s: Decimal('NaN'))
    s = text.strip()
    found, start, end = ({}, -1, 0)
    for _ in range(64):
        pos = s.find('{', end)
        if pos == -1:
            break
        try:
            obj, end = decoder.raw_decode(s, pos)
            found, start = (obj, pos)
        except (ValueError, RecursionError, ArithmeticError):
            return ({}, False)
    else:
        return ({}, False)
    return (found, start == 0 and end == len(s))


def number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float, Decimal, str)):
        raise ValueError
    s = str(x).strip()
    if len(s) > 100 or not re.fullmatch('[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d{1,3})?(?:\\s*/\\s*[+-]?\\d+)?', s):
        raise ValueError
    a, _, b = s.partition('/')
    return Fraction(a.strip()) / int(b or '1')


def same(got, want, tol=0):
    try:
        return abs(number(got) - number(want)) <= number(tol)
    except (ValueError, ArithmeticError):
        return False


