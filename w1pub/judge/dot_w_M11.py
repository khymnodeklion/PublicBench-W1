# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from collections import Counter


def validate(k, v, d, e):
    return isinstance(v, list) and len(v) == e['minimum'] and all((isinstance(g, list) and g and all((type(x) is int and x > 0 for x in g)) and (sum(g) + len(g) * d['kerf'] <= d['stock']) for g in v)) and (Counter((x for g in v for x in g)) == Counter(d['need']))


