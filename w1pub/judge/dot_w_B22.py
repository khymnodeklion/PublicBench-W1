# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。



def limits(d, vehicle):
    length, width, height = d['bays'][vehicle]
    if 'doors' in d:
        door_width, door_height = d['doors'][vehicle]
        width, height = (min(width, door_width), min(height, door_height))
    return (length, width, height)


def validate(k, p, d, e):
    return isinstance(p, dict) and p.keys() == e['placement'].keys() and all((isinstance(v, list) and len(v) == 3 and all((type(a) is int for a in v)) and (sorted(v) == sorted(d['box'])) and all((a <= b for a, b in zip(v, limits(d, x)))) for x, v in p.items()))


