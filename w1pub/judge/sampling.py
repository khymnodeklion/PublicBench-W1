# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json
import re


SINGLE = 33


def tests_of(c):
    """返回 [(名字, 能测出的批次掩码, 价钱)]；单测排在最后。"""
    out = []
    for t in c['tests']:
        miss = {b for b, f in enumerate(c['factory']) if f in t['miss']}
        det = 0
        for b in t['pool']:
            if b not in miss:
                det |= 1 << b
        out.append((t['name'], det, t['cost']))
    if c.get('singles', True):
        for b in range(c['n']):
            out.append((f'单测B{b + 1}', 1 << b, SINGLE))
    return out


def label(c, h):
    return '无' if h == c['n'] else f'B{h + 1}'


def walk(c, tree):
    """按真实规则走一遍每种可能；返回 (最坏花费, 出错的可能列表)。"""
    tests = {name: (det, cost) for name, det, cost in tests_of(c)}
    worst, wrong = (0, [])
    for h in range(c['n'] + 1):
        node, spent, steps = (tree, 0, 0)
        while isinstance(node, dict) and '测' in node and (steps < 60):
            name = str(node.get('测', '')).strip()
            if name not in tests:
                node = None
                break
            det, cost = tests[name]
            spent += cost
            node = node.get('阳') if h < c['n'] and det >> h & 1 else node.get('阴')
            steps += 1
        if not isinstance(node, dict) or str(node.get('结论', '')).strip().upper() != label(c, h).upper():
            wrong.append(label(c, h))
        worst = max(worst, spent)
    return (worst, wrong)


def parse(text):
    m = re.search('\\{.*\\}', text.strip(), re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def grade(text, c):
    a = parse(text) if isinstance(text, str) else text
    if not isinstance(a, dict) or not isinstance(a.get('方案'), dict):
        return (0, '没读到 JSON 或缺少 方案', {}, False)
    worst, wrong = walk(c, a['方案'])
    if wrong:
        return (0, '这些情况找错或走不通：' + '、'.join(wrong), {'找错': wrong}, True)
    gap = (worst - c['opt']) / c['opt']
    score = max(0.0, 100 - 300 * gap)
    told = a.get('最坏花费')
    ok = type(told) is int and told == worst
    if not ok:
        score = max(0.0, score - 10)
    why = f"都能找对；最坏花费 {worst}，最优 {c['opt']}，高出 {gap:.1%}；自报 {told}{('' if ok else '（不符，扣10）')}"
    return (round(score, 1), why, {'最坏': worst, '最优': c['opt'], '差距': round(gap, 4), '自报对': ok}, True)



def judge(clean, answers, cfg):
    score, why, parts, _ = grade(clean, cfg["c"])
    return dict(score=score, reason=why, metrics=parts)
