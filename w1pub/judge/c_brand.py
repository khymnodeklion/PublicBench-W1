# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import subprocess
import json
import os
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_brand'


FONT_STACK = '"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif'


def hex_rgb(h):
    h = h.lstrip('#')
    return tuple((int(h[i:i + 2], 16) for i in (0, 2, 4)))


def lum(c):

    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def copy_strings(p):
    c = p['copy']
    out = [c['h1'], c['sub'], c['cta'], c['features_title'], c['pricing_title'], c['note'], c['faq_title']]
    for t, d in c['features']:
        out += [t, d]
    for name, price, items in c['plans']:
        out += [name, f'¥{price}', '/月' if price else '', *items]
    out += [c['buy']]
    for q, a in c['faqs']:
        out += [q, a]
    return [s for s in out if s]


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


EXTRA_JOB = lambda: {'measure': (HERE / 'measure.js').read_text(encoding='utf-8')}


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


def px(v):
    m = re.fullmatch('(-?[\\d.]+)px', str(v).strip())
    return float(m.group(1)) if m else None


def same(c, hexv):
    return c is not None and c[3] >= 0.999 and all((abs(c[i] - hex_rgb(hexv)[i]) <= 1 for i in range(3)))


def in_palette(c, pal):
    return any((same(c, v) for v in pal.values()))


def has(e, cls):
    return cls in e['cls'].split()


def under(e, cls):
    """元素本身或祖先带这个类名（按整个类名比，featured 不算 feature）。"""
    return re.search('\\.' + re.escape(cls) + '(?=[.>]|$)', e['sel']) is not None


def norm_family(s):
    return re.sub('\\s+', '', s.replace("'", '"')).lower()


WEIGHTS = {'品牌色用对位置': 15, '只用色板里的颜色': 10, '字号只用字号阶梯': 10, '字体统一': 5, '间距是网格的倍数': 10, '圆角只用规定的': 5, '标题层级': 10, '正文行距': 5, '正文行长': 5, '标题左对齐': 5, '文字对比度': 10, '手机不横向滚动': 5, '手机按钮够大': 5}


FREE = ('圆角只用规定的', '标题层级', '标题左对齐', '文字对比度', '手机不横向滚动')


def violations_score(n):
    """n 是违规个数，或违规说明的列表（同一个元素在两个宽度都违规只算一次）。"""
    if not isinstance(n, int):
        n = len({str(x).split(' ')[0].replace('（手机）', '') for x in n})
    return max(0.0, 1 - n / 3)


def check(p: dict, m: dict):
    """返回 {检查名: (得分 0~1, 说明)}，以及文案齐全的比例。"""
    pal, d, mob = (p['palette'], m['desktop'], m['mobile'])
    els = d['els']
    res = {}
    text_els = [e for e in els if e['textLen'] > 0]
    sq = lambda s: re.sub('\\s+', '', s or '')
    body = sq(d.get('text', ''))
    strings = copy_strings(p)
    found = sum((sq(s) in body for s in strings))
    c = p['copy']

    def box(cls, title):
        """找标题是 title 的那张卡片：卡片文字以标题开头（标题在卡片最前面）；找不到再退一步找唯一含这个标题的卡片。"""
        cand = [e for e in els if has(e, cls) and e.get('inner') is not None]
        bx = [e for e in cand if sq(e['inner']).startswith(sq(title))]
        if len(bx) != 1:
            bx = [e for e in cand if sq(title) in sq(e['inner'])]
        return bx[0] if len(bx) == 1 else None
    price_in = lambda price, s: re.search('¥\\s*' + str(price) + '(?!\\d)', s or '') is not None
    bound = []
    for i, (name, price, items) in enumerate(c['plans']):
        bx = box('plan', name)
        others = [pr for j, (_, pr, _) in enumerate(c['plans']) if j != i]
        bound.append(bx is not None and price_in(price, bx['inner']) and (not any((price_in(o, bx['inner']) for o in others))) and all((sq(x) in sq(bx['inner']) for x in items)) and (('/月' in bx['inner']) == bool(price)))
        bound.append(bx is not None and has(bx, 'featured') == (i == c['featured']))
    for tt, dd in c['features']:
        bx = box('feature', tt)
        bound.append(bx is not None and sq(dd) in sq(bx['inner']))
    for q, a_ in c['faqs']:
        bx = box('qa', q)
        bound.append(bx is not None and sq(a_) in sq(bx['inner']))
    content = found / len(strings) * sum(bound) / len(bound)

    def bg_of(pred):
        return [e for e in els if pred(e)]
    html_el = next((e for e in els if e['tag'] == 'html'))
    body_el = next((e for e in els if e['tag'] == 'body'))
    page_bg = body_el['effBg']
    items = []
    items.append(('整页底色是 surface', same(page_bg, pal['surface'])))
    hero = bg_of(lambda e: e['id'] == 'hero')
    items.append(('首屏底色是 primary', bool(hero) and same(hero[0]['effBg'], pal['primary'])))
    btns = bg_of(lambda e: has(e, 'cta') or has(e, 'buy'))
    items.append(('主按钮底色是 accent', len(btns) >= 4 and all((same(e['bg'], pal['accent']) for e in btns))))
    items.append(('主按钮圆角', len(btns) >= 4 and all((all((px(x) == p['r1'] for x in e['radius'])) for e in btns))))
    cards = bg_of(lambda e: has(e, 'feature') or has(e, 'plan'))
    items.append(('卡片底色是 surface_alt', len(cards) >= 6 and all((same(e['bg'], pal['surface_alt']) for e in cards))))
    items.append(('卡片圆角', len(cards) >= 6 and all((all((px(x) == p['r2'] for x in e['radius'])) for e in cards))))
    plans = [e for e in els if has(e, 'plan')]
    feat = [e for e in plans if has(e, 'featured')]
    rest = [e for e in plans if not has(e, 'featured')]
    bok = lambda e, w, col: all((abs(b['w'] - w) < 0.01 and b['style'] == 'solid' and same(b['color'], pal[col]) for b in e['borders']))
    items.append(('推荐套餐边框', len(feat) == 1 and bok(feat[0], 2, 'accent')))
    items.append(('其他套餐边框', len(rest) == 2 and all((bok(e, 1, 'border') for e in rest))))
    heads = [e for e in text_els if e['tag'] in ('h2', 'h3') or (e['tag'] == 'p' and (under(e, 'feature') or under(e, 'qa')))]
    items.append(('标题和正文用 ink', bool(heads) and all((same(e['color'], pal['ink']) for e in heads))))
    want_sec = []
    for e in text_els:
        if has(e, 'period') or has(e, 'note'):
            target = 'muted' if contrast(hex_rgb(pal['muted']), e['effBg']) >= 4.5 else 'ink'
            want_sec.append(same(e['color'], pal[target]))
    items.append(('次要文字的颜色', len(want_sec) >= 2 and all(want_sec)))
    bad = [n for n, ok in items if not ok]
    res['品牌色用对位置'] = (sum((ok for _, ok in items)) / len(items), '；'.join(bad) or '全对')
    both = [dict(e, sel=e['sel']) for e in els] + [dict(e, sel=e['sel'] + '（手机）') for e in mob['els']]
    bad = []
    for e in both:
        if e['textLen'] and (not in_palette(e['color'], pal)):
            bad.append(f"{e['sel']} 字色")
        if e['bg'] and e['bg'][3] > 0 and (not in_palette(e['bg'], pal)):
            bad.append(f"{e['sel']} 底色")
        if e['bgImage'] != 'none':
            bad.append(f"{e['sel']} 用了背景图或渐变")
        for b in e['borders']:
            if b['w'] > 0 and b['style'] not in ('none', 'hidden') and (not in_palette(b['color'], pal)):
                bad.append(f"{e['sel']} 边框色")
                break
    res['只用色板里的颜色'] = (violations_score(bad), '；'.join(bad[:3]) or '全对')
    text_both = [e for e in both if e['textLen'] > 0]
    bad = [f"{e['sel']} {e['fontSize']}px" for e in text_both if not any((abs(e['fontSize'] - s) <= 0.5 for s in p['scale']))]
    res['字号只用字号阶梯'] = (violations_score(bad), '；'.join(bad[:3]) or '全对')
    bad = [e['sel'] for e in text_els if norm_family(e['fontFamily']) != norm_family(FONT_STACK)]
    res['字体统一'] = (violations_score(len(bad)), '；'.join(bad[:3]) or '全对')
    bad = []
    for e in els:
        if e['tag'] == 'html':
            continue
        vals = list(e['padding']) + list(e['margin']) + [g for g in e['gap'] if g != 'normal']
        for v in vals:
            x = px(v)
            if x is None or abs(x / p['unit'] - round(x / p['unit'])) > 0.01:
                bad.append(f"{e['sel']} {v}")
                break
    res['间距是网格的倍数'] = (violations_score(len(bad)), '；'.join(bad[:3]) or '全对')
    allowed = {0.0, float(p['r1']), float(p['r2'])}
    bad = [e['sel'] for e in els if any((px(x) is None or px(x) not in allowed for x in e['radius']))]
    res['圆角只用规定的'] = (violations_score(len(bad)), '；'.join(bad[:3]) or '全对')
    fs = lambda pred: [e['fontSize'] for e in text_els if pred(e)]
    h1, h2, h3 = (fs(lambda e: e['tag'] == 'h1'), fs(lambda e: e['tag'] == 'h2'), fs(lambda e: e['tag'] == 'h3'))
    body_p = fs(lambda e: e['tag'] == 'p' and (under(e, 'feature') or under(e, 'qa')))
    ok = len(h1) == 1 and len(h2) == 3 and (len(h3) >= 9) and body_p and (len(set(h2)) == 1) and (len(set(h3)) == 1) and (h1[0] > h2[0] > h3[0] > max(body_p)) and all((abs(x - p['base']) <= 0.5 for x in body_p))
    res['标题层级'] = (1.0 if ok else 0.0, '对' if ok else f'h1 {h1} h2 {sorted(set(h2))} h3 {sorted(set(h3))} 正文 {sorted(set(body_p))}')
    ps = [e for e in text_els if e['tag'] == 'p']
    bad = []
    for e in ps:
        lh = px(e['lineHeight'])
        if lh is None or not 1.5 - 0.01 <= lh / e['fontSize'] <= 1.9 + 0.01:
            bad.append(f"{e['sel']} {e['lineHeight']}")
    res['正文行距'] = (violations_score(len(bad)), '；'.join(bad[:3]) or '全对')
    bad = [f"{e['sel']} 宽 {round(e['rect']['w'])}" for e in ps if e['rect']['w'] > p['measure'] * e['fontSize'] + 1]
    res['正文行长'] = (violations_score(len(bad)), '；'.join(bad[:3]) or '全对')
    xs = []
    for e in text_els:
        if e['tag'] == 'h1' and '#hero' in e['sel'] or (e['tag'] == 'h2' and any((f'#{s}' in e['sel'] for s in ('features', 'pricing', 'faq')))):
            xs.append(e['textX'])
    ok = len(xs) == 4 and None not in xs and (max(xs) - min(xs) <= 1)
    res['标题左对齐'] = (1.0 if ok else 0.0, '对' if ok else f'左边缘 {[round(x) if x is not None else None for x in xs]}')
    bad = []
    for e in text_both:
        if not e['color'] or not e.get('effBg'):
            continue
        fg = e['color'] if e['color'][3] >= 1 else [e['color'][i] * e['color'][3] + e['effBg'][i] * (1 - e['color'][3]) for i in range(3)]
        large = e['fontSize'] >= 24 or (e['fontSize'] >= 18.66 and int(e['fontWeight']) >= 700)
        cr = contrast(fg, e['effBg'])
        if cr < (3 if large else 4.5) - 0.005:
            bad.append(f"{e['sel']} {cr:.2f}")
    res['文字对比度'] = (violations_score(bad), '；'.join(bad[:3]) or '全对')
    ok = mob['scrollWidth'] <= mob['vw'] + 1
    res['手机不横向滚动'] = (1.0 if ok else 0.0, '对' if ok else f"页面宽 {mob['scrollWidth']}")
    taps = [e for e in mob['els'] if e['tag'] in ('a', 'button')]
    bad = [f"{e['sel']} {round(e['rect']['w'])}×{round(e['rect']['h'])}" for e in taps if e['rect']['w'] < 44 - 0.5 or e['rect']['h'] < 44 - 0.5]
    res['手机按钮够大'] = (violations_score(len(bad)) if taps else 0.0, '；'.join(bad[:3]) or ('全对' if taps else '没有按钮'))
    return (res, content)


def grade(text: str, spec: dict, driver=run_driver):
    """返回 (score, detail, format_clean, results)。"""
    p = spec['params']
    html, clean = extract_html(text)
    if html is None:
        return (0.0, '没有找到网页代码', False, {})
    m = driver(html)
    if any((m.get(k, {}).get('error') for k in ('desktop', 'mobile'))):
        return (0.0, '页面打不开：' + str(m.get('desktop', {}).get('error') or m.get('mobile', {}).get('error'))[:120], clean, {})
    res, content = check(p, m)
    gated = res['品牌色用对位置'][0] < 0.5
    if gated:
        for k in FREE:
            s, why = res[k]
            res[k] = (s / 2, why + '（没按品牌上色，只算一半）')
    raw = sum((WEIGHTS[k] * s for k, (s, _) in res.items())) / 100
    score = raw * content
    lines = [f'{k} {s * WEIGHTS[k]:.1f}/{WEIGHTS[k]}：{why}' for k, (s, why) in res.items()]
    detail = f'规范得分 {raw * 100:.1f}，文案齐全 {content:.0%}。' + ' | '.join(lines)
    return (score, detail, clean, {k: s for k, (s, _) in res.items()})



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if False else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
