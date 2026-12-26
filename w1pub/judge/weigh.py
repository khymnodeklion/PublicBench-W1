# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from fractions import Fraction
import json


PARTS = dict(失效记录=10, 单独定下=20, 定不下=15, 货重=35, 补测=20)


def read(text):
    if not isinstance(text, str) or len(text) > 100000:
        return ({}, False)
    dec = json.JSONDecoder()
    s, found, end, start = (text.strip(), {}, 0, -1)
    while True:
        pos = s.find('{', end)
        if pos == -1:
            break
        try:
            obj, end = dec.raw_decode(s, pos)
        except ValueError:
            end = pos + 1
            continue
        if isinstance(obj, dict):
            found, start = (obj, pos)
    return (found, start == 0 and end == len(s))


def norm(x):
    return x.strip().replace('号', '#') if isinstance(x, str) else x


def grade(text, c):
    a, clean = read(text)
    key = c['answer']
    parts, why = ({}, [])
    ex = a.get('excluded')
    parts['失效记录'] = PARTS['失效记录'] if isinstance(ex, list) and sorted(map(norm, ex)) == key['excluded'] else 0
    off = a.get('offsets')
    off = {norm(k): v for k, v in off.items()} if isinstance(off, dict) else None
    parts['单独定下'] = PARTS['单独定下'] if off == key['offsets'] else 0
    unk = a.get('unknown')
    parts['定不下'] = PARTS['定不下'] if isinstance(unk, list) and sorted(map(norm, unk)) == key['unknown'] else 0
    sh = a.get('shipments') if isinstance(a.get('shipments'), dict) else {}
    hit = [k for k, v in key['shipments'].items() if norm(sh.get(k)) == v and type(sh.get(k)) is type(v)]
    parts['货重'] = Fraction(PARTS['货重'] * len(hit), len(key['shipments']))
    pr = a.get('probes')
    parts['补测'] = 0
    if isinstance(pr, list) and all((isinstance(x, str) for x in pr)):
        ids = {p['id']: p for p in c['probes']}
        chosen = sorted(set(map(norm, pr)))
        if chosen == key['probes']:
            parts['补测'] = PARTS['补测']
        elif chosen and all((x in ids for x in chosen)):
            rows = c['valid_rows'] + [ids[x]['row'] for x in chosen]
            rk = c['rank']
            if all((rk(rows + [t]) == rk(rows) for t in c['targets'])):
                parts['补测'] = PARTS['补测'] // 2
                why.append('补测能定全，但不是最省')
    score = float(sum(parts.values()))
    miss = [k for k, v in parts.items() if v != PARTS[k]]
    why.insert(0, f"货重对 {len(hit)}/{len(key['shipments'])}" + (f"；未满分项：{'、'.join(miss)}" if miss else ''))
    return (score, '。'.join(why), parts, clean)



def judge(clean, answers, cfg):
    from .weigh_rank import rank
    score, why, parts, _ = grade(clean, dict(cfg["case"], rank=rank))
    return dict(score=score, reason=why, metrics={k: float(v) for k, v in parts.items()})
