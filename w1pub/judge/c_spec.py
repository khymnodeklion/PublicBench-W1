# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json
import re
import unicodedata
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_spec'


def extract(text):
    """取最后一个含 deviations 的 JSON 对象。返回 (对象, 是否只有这一个 JSON)。"""
    if not isinstance(text, str):
        return (None, False)
    dec = json.JSONDecoder()
    found, pos = ([], 0)
    while (start := text.find('{', pos)) >= 0:
        try:
            obj, end = dec.raw_decode(text, start)
        except (json.JSONDecodeError, RecursionError):
            pos = start + 1
            continue
        if isinstance(obj, dict) and 'deviations' in obj:
            found.append((obj, start, end))
        pos = end
    if not found:
        return (None, False)
    obj, start, end = found[-1]
    clean = len(found) == 1 and text.strip() == text[start:end].strip()
    return (obj, clean)


CN_NUM = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _cn_int(s):
    if s.isdigit():
        return int(s)
    if s == '十':
        return 10
    if s.startswith('十'):
        return 10 + CN_NUM[s[1]]
    if s.endswith('十'):
        return CN_NUM[s[0]] * 10
    if '十' in s:
        return CN_NUM[s[0]] * 10 + CN_NUM[s[2]]
    return CN_NUM[s]


def norm_clause(c):
    """条款号：认 3.1、３．１（全角）、3。1、第3章第1条、第三章第一条、§3.1 这些写法。"""
    s = unicodedata.normalize('NFKC', str(c)).strip()
    m = re.search('第\\s*([0-9一二三四五六七八九十]+)\\s*[章节部分]\\s*第?\\s*([0-9一二三四五六七八九十]+)\\s*[条款项]?', s)
    if m:
        try:
            return f'{_cn_int(m.group(1))}.{_cn_int(m.group(2))}'
        except (KeyError, IndexError):
            pass
    m = re.search('(\\d+)\\s*[.。、．-]\\s*(\\d+)', s)
    return f'{int(m.group(1))}.{int(m.group(2))}' if m else s


def norm_func(f):
    s = str(f).strip().strip('`').strip()
    s = re.sub('\\(.*\\)$', '', s).strip()
    return s.split('.')[-1].lower()


def grade(text, spec):
    obj, clean = extract(text)
    truth = spec['truth']
    k = len(truth)
    if obj is None or not isinstance(obj.get('deviations'), list):
        return (0.0, '没有找到含 deviations 的 JSON。', False, {t['site']: False for t in truth})
    hit, wrong, notes = ({}, 0, [])
    for item in obj['deviations']:
        if not isinstance(item, dict):
            wrong += 1
            continue
        c, f = (norm_clause(item.get('clause', '')), norm_func(item.get('function', '')))
        match = next((t for t in truth if c in t['clauses'] and f in t['functions']), None)
        if match is None or match['site'] in hit:
            wrong += 1
            notes.append(f'{c} {f}')
        else:
            hit[match['site']] = True
    score = max(0, len(hit) - wrong) / k
    passed = {t['site']: t['site'] in hit for t in truth}
    detail = f'找对 {len(hit)}/{k}，报错 {wrong} 条，得分 {score:.3f}。'
    missed = [f"{t['clause']} {t['function']}" for t in truth if t['site'] not in hit]
    if missed:
        detail += ' 漏报：' + '；'.join(missed) + '。'
    if notes:
        detail += ' 多报或报错：' + '；'.join(notes[:8]) + '。'
    return (score, detail, clean, passed)



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if True else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
