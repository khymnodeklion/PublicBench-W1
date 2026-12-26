# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import subprocess
import json
import os
import math
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_layout'


TOL = 2.0


def ids(p):
    return ['header', 'banner', 'sidebar'] + [f'card-{i}' for i in range(1, p['n'] + 1)] + ['footer']


def layout(p, vw):
    """按规格算出某个宽度下每块应在的位置：{id: (x, y, w, h)}。"""
    cw = min(p['M'], vw - 2 * p['P'])
    cx = (vw - cw) / 2
    top = p['Hh'] + p['T']
    wide = vw >= 1024
    cols = p['C'] if wide else 2 if vw >= 768 else 1
    hb = p['Hb'] if vw >= 768 else p['Hbm']
    G = p['G']
    if wide:
        mw = cw - p['S'] - G
        mx = cx + (p['S'] + G if p['side'] == 'left' else 0)
    else:
        mw, mx = (cw, cx)
    out = {'header': (0, 0, vw, p['Hh']), 'banner': (mx, top, mw, hb)}
    cardw = (mw - (cols - 1) * G) / cols
    rows = math.ceil(p['n'] / cols)
    for i in range(p['n']):
        rr, cc = divmod(i, cols)
        out[f'card-{i + 1}'] = (mx + cc * (cardw + G), top + hb + G + rr * (p['Hc'] + G), cardw, p['Hc'])
    mainh = hb + G + rows * p['Hc'] + (rows - 1) * G
    if wide:
        sx = cx if p['side'] == 'left' else cx + cw - p['S']
        out['sidebar'] = (sx, top, p['S'], mainh)
        content = mainh
    else:
        out['sidebar'] = (cx, top + mainh + G, cw, p['Hs'])
        content = mainh + G + p['Hs']
    out['footer'] = (0, top + content + p['T'], vw, p['Hf'])
    return out


def extract_html(text: str):
    if not isinstance(text, str) or not text.strip() or len(text) > 200000:
        return (None, False)
    blocks = re.findall('```[ \\t]*([A-Za-z]*)[ \\t]*\\n(.*?)```', text, re.S)
    html = [b for lang, b in blocks if lang.lower() == 'html']
    if html:
        return (html[-1], len(html) == 1)
    if blocks:
        return (blocks[-1][1], False)
    m = re.search('(?is)<!doctype html.*</html>|<html.*</html>', text)
    if m:
        return (m.group(0), False)
    return (None, False)


EXTRA_JOB = lambda: {}


def run_driver(html: str, job: dict | None=None, timeout: int=180, *, in_hall: bool=False):
    """调用 driver.cjs，网页和任务走标准输入。考场用断网的浏览器镜像（in_hall=True，或环境变量 CLAUDE_PAGE_DRIVER=hall）；
    其他情况用 CLAUDE_PAGE_DRIVER 给的命令前缀（默认 node）。和 C前1 的接法相同。"""
    payload = json.dumps({'html': html, **(job or {}), **EXTRA_JOB()}, ensure_ascii=False).encode('utf-8')
    script = HERE / 'driver.cjs'
    prefix = os.environ.get('CLAUDE_PAGE_DRIVER', 'node')
    if in_hall or prefix == 'hall':
        from . import _box as isolation
        cmd = ['env', 'NODE_PATH=/opt/hall/node_modules', 'node', '-e', script.read_text(encoding='utf-8')]
        out = isolation.run(isolation.BROWSER, cmd, payload, timeout=timeout)
    else:
        out = subprocess.run([*prefix.split(), str(script)], input=payload, capture_output=True, timeout=timeout)
    if out.returncode != 0:
        raise RuntimeError('driver failed: ' + out.stderr.decode('utf-8', errors='replace')[-500:])
    return json.loads(out.stdout)


def match(got, want, name=None):
    if not got or not got['visible']:
        return False
    if name is not None and name.lower() not in (got.get('text') or '').lower():
        return False
    return all((abs(got[k] - v) <= TOL for k, v in zip(('x', 'y', 'w', 'h'), want)))


def grade(text: str, spec: dict, driver=run_driver):
    """返回 (score, detail, format_clean, per_width)。每个宽度：页头、横幅、侧栏、卡片（按张数比例）、页脚五组平均；再对宽度平均。"""
    p = spec['params']
    html, clean = extract_html(text)
    if html is None:
        return (0.0, '没有找到网页代码', False, {})
    widths = list(spec['widths'])
    seen = driver(html, {'widths': widths, 'ids': ids(p)})
    per, notes = ({}, [])
    for vw in widths:
        s = seen.get(str(vw)) or seen.get(vw) or {}
        if s.get('error'):
            per[vw] = 0.0
            notes.append(f'{vw}：页面打不开')
            continue
        want = layout(p, vw)
        got = s['rects']
        groups = {k: float(match(got.get(k), want[k], k)) for k in ('header', 'banner', 'sidebar', 'footer')}
        cards = [match(got.get(f'card-{i}'), want[f'card-{i}'], f'card-{i}') for i in range(1, p['n'] + 1)]
        groups['cards'] = sum(cards) / len(cards)
        per[vw] = sum(groups.values()) / len(groups)
        bad = [k for k, v in groups.items() if v < 1]
        if bad:
            k = bad[0] if bad[0] != 'cards' else next((f'card-{i}' for i in range(1, p['n'] + 1) if not cards[i - 1]))
            g = got.get(k)
            gv = '没有' if not g else f"({g['x']:.0f},{g['y']:.0f},{g['w']:.0f},{g['h']:.0f})"
            notes.append(f"{vw}：{'、'.join(bad)} 不对，比如 #{k} 应为 ({','.join((f'{v:.0f}' for v in want[k]))}) 实为 {gv}")
    score = sum(per.values()) / len(per)
    detail = f"各宽度得分 {', '.join((f'{w}:{per[w]:.2f}' for w in widths))}。" + ('；'.join(notes) if notes else '全部对上。')
    return (score, detail, clean, per)



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if False else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
