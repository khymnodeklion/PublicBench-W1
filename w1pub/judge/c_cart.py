# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import subprocess
import json
import os
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_cart'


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


def cents(s):
    m = re.fullmatch('\\s*¥(\\d+)\\.(\\d{2})\\s*', s or '')
    return int(m.group(1)) * 100 + int(m.group(2)) if m else None


def observed(seen, p):
    if seen.get('error'):
        return None
    lines = [[i, (n or '').strip(), int(q) if q and q.strip().lstrip('-').isdigit() else q] for i, n, q in seen['lines']]
    return {'lines': lines, 'inc_disabled': sorted(seen['inc_disabled']), 'msg': (seen['msg'] or '').strip(), 'line_amounts': [[i, (a or '').strip()] for i, a in seen['line_amounts']], 'products': [[i, (n or '').strip(), (pr or '').strip()] for i, n, pr in seen['products']], 'subtotal': cents(seen['subtotal']), 'discount': cents(seen['discount']), 'shipping': cents(seen['shipping']), 'total': cents(seen['total']), 'count': int(seen['count']) if (seen['count'] or '').strip().isdigit() else seen['count'], 'add_disabled': sorted(seen['add_disabled'])}


def grade(text: str, spec: dict, driver=run_driver):
    """返回 (score, detail, format_clean, passed_by_scenario)。"""
    p = spec['params']
    html, clean = extract_html(text)
    if html is None:
        return (0.0, '没有找到网页代码', False, {})
    scs = spec['scenarios']
    seen = driver(html, {'scenarios': [{'steps': s['steps']} for s in scs], 'ids': [x['id'] for x in p['products']]})['scenarios']
    passed = []
    for s, got in zip(scs, seen):
        o = observed(got, p)
        passed.append(o is not None and all((o[f] == s['expect'][f] for f in s['fields'])))
    target = [ok for s, ok in zip(scs, passed) if s['bug'] in p['bugs']]
    regress = [ok for s, ok in zip(scs, passed) if s['bug'] not in p['bugs']]
    score = max(0.0, (sum(target) - regress.count(False)) / len(target))
    broken = sorted({s['bug'] for s, ok in zip(scs, passed) if s['bug'] not in p['bugs'] and (not ok)})
    fixed = sorted({b for b in p['bugs'] if all((ok for s, ok in zip(scs, passed) if s['bug'] == b))})
    detail = f"埋的 {len(p['bugs'])} 个 bug 修好 {len(fixed)} 个（场景 {sum(target)}/{len(target)}）；回归场景坏了 {regress.count(False)} 个" + (f"（{'、'.join(broken)}）" if broken else '') + '。'
    return (score, detail, clean, {f"{s['bug']}#{i}": ok for i, (s, ok) in enumerate(zip(scs, passed))})



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if False else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
