# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import random
import subprocess
import json
import os
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_table'


EMPTY_TEXT = '没有匹配的记录'


DATASETS = {'staff': {'label': '员工花名册', 'fields': [('id', '工号', 'int'), ('name', '姓名', 'text'), ('dept', '部门', 'text'), ('salary', '月薪（元）', 'int'), ('joined', '入职日期', 'date')], 'values': {'dept': ['财务部', '技术部', '销售部', '行政部', '市场部']}, 'search': ['name', 'dept']}, 'product': {'label': '商品清单', 'fields': [('id', '编号', 'int'), ('name', '品名', 'text'), ('brand', '品牌', 'text'), ('stock', '库存', 'int'), ('updated', '盘点日期', 'date')], 'values': {'brand': ['Acme', 'acorn', 'Bolt', 'bright', 'Cedar', '東方']}, 'search': ['name', 'brand']}, 'ticket': {'label': '工单列表', 'fields': [('id', '单号', 'int'), ('title', '标题', 'text'), ('owner', '负责人', 'text'), ('minutes', '耗时（分钟）', 'int'), ('opened', '开单日期', 'date')], 'values': {}, 'search': ['title', 'owner']}}


def sort_key(v, typ):
    if typ == 'int':
        return v
    return v


def view(rows, p, sort=None, desc=False, query=''):
    ds = DATASETS[p['kind']]
    types = {k: t for k, _, t in ds['fields']}
    q = query.strip().lower()
    out = [x for x in rows if not q or any((q in str(x[k] or '').lower() for k in p['search']))]
    out.sort(key=lambda x: x['id'])
    if sort:
        typ = types[sort]
        have = [x for x in out if x[sort] is not None]
        none = [x for x in out if x[sort] is None]
        have.sort(key=lambda x: x['id'])
        have.sort(key=lambda x: sort_key(x[sort], typ), reverse=desc)
        if desc:
            groups = {}
            for x in have:
                groups.setdefault(x[sort], []).append(x)
            have = [y for v in sorted(groups, key=lambda v: sort_key(v, typ), reverse=True) for y in sorted(groups[v], key=lambda x: x['id'])]
        out = have + none
    return out


def state(rows, p, page=1, **kw):
    out = view(rows, p, **kw)
    size = p['page_size']
    pages = (len(out) + size - 1) // size
    if not out:
        return {'ids': [], 'page': '0/0', 'empty': True, 'prev_disabled': True, 'next_disabled': True}
    chunk = out[(page - 1) * size:page * size]
    return {'ids': [str(x['id']) for x in chunk], 'page': f'{page}/{pages}', 'empty': False, 'prev_disabled': page == 1, 'next_disabled': page == pages}


def pick_query(rows, p, r):
    """挑一个命中 1~2 页之间的英文片段，换成数据里根本没有的大小写写法，前后加空格。
    这样「区分大小写」或「不去空格」的搜索一定会漏行。找不到才退回中文词。"""
    texts = [str(x[k] or '') for x in rows for k in p['search']]
    size = p['page_size']
    subs = set()
    for t in texts:
        for w in re.findall('[A-Za-z]+', t):
            for n in (2, 3, 4):
                for i in range(len(w) - n + 1):
                    subs.add(w[i:i + n].lower())
    subs = sorted(subs)
    r.shuffle(subs)
    for lo in (size, 1):
        for w in subs:
            hit = view(rows, p, query=w)
            if not lo < len(hit) <= 2 * size:
                continue
            for odd in (''.join((c.upper() if i % 2 == j else c.lower() for i, c in enumerate(w))) for j in (0, 1)):
                if not any((odd in t for t in texts)):
                    return '  ' + odd + ' '
    words = sorted({w for t in texts for w in re.findall('[一-鿿]{2,}', t)})
    r.shuffle(words)
    for w in words:
        if size < len(view(rows, p, query=w)) <= 2 * size:
            return '  ' + w + ' '
    return '  ' + (words or ['a'])[0] + ' '


def field_query(rows, p, key, r):
    """挑一个只在 key 这一列出现、别的可搜列里都没有的片段：只搜一部分列的页面在这一场一定漏行。"""
    others = [str(x[k] or '').lower() for x in rows for k in p['search'] if k != key]
    own = [str(x[key] or '') for x in rows]
    cands = set()
    for t in own:
        for w in re.findall('[A-Za-z]+|[一-鿿]+', t):
            for n in (2, 3, 4):
                for i in range(len(w) - n + 1):
                    cands.add(w[i:i + n].lower())
    cands = sorted(cands)
    r.shuffle(cands)
    best = None
    for w in cands:
        if any((w in t for t in others)):
            continue
        hit = len(view(rows, p, query=w))
        if 2 <= hit < len(rows):
            best = w
            break
        if hit and best is None:
            best = w
    if best is None:
        return None
    odd = ''.join((c.upper() if i % 2 else c.lower() for i, c in enumerate(best)))
    return ' ' + odd + '  '


def scenarios(seed: int, p: dict, rows: list):
    r = random.Random(f'C前1|{seed}|scenarios')
    size = p['page_size']
    pages = (len(rows) + size - 1) // size
    th = lambda k: f'th[data-key="{k}"]'
    q = pick_query(rows, p, r)
    s = []
    s.append(('初始显示第 1 页、按 id 升序', [], state(rows, p)))
    s.append(('翻到最后一页', [['click', '#next']] * (pages - 1), state(rows, p, page=pages)))
    s.append(('翻页后再往回翻', [['click', '#next']] * 2 + [['click', '#prev']], state(rows, p, page=2)))
    s.append(('数值列升序（按数值，不按字面）', [['click', th(p['num_key'])]], state(rows, p, sort=p['num_key'])))
    s.append(('数值列再点一次变降序', [['click', th(p['num_key'])]] * 2, state(rows, p, sort=p['num_key'], desc=True)))
    s.append(('降序时空值仍在最后一页末尾', [['click', th(p['null_key'])]] * 2 + [['click', '#next']] * (pages - 1), state(rows, p, sort=p['null_key'], desc=True, page=pages)))
    s.append(('日期列升序翻到最后一页', [['click', th(p['date_key'])]] + [['click', '#next']] * (pages - 1), state(rows, p, sort=p['date_key'], page=pages)))
    s.append(('文本列升序，值相同按 id', [['click', th(p['text_key'])]], state(rows, p, sort=p['text_key'])))
    s.append(('换一列从升序开始', [['click', th(p['num_key'])], ['click', th(p['date_key'])]], state(rows, p, sort=p['date_key'])))
    s.append(('搜索不分大小写、忽略前后空格，保持排序', [['click', th(p['num_key'])], ['fill', '#q', q]], state(rows, p, sort=p['num_key'], query=q)))
    s.append(('翻页后再搜索回到第 1 页', [['click', '#next'], ['click', '#next'], ['fill', '#q', q]], state(rows, p, query=q)))
    s.append(('翻页后再排序回到第 1 页', [['click', '#next'], ['click', '#next'], ['click', th(p['num_key'])]], state(rows, p, sort=p['num_key'])))
    s.append(('第三次点同一列又是升序', [['click', th(p['date_key'])]] * 3, state(rows, p, sort=p['date_key'])))
    zh = {k: z for k, z, _ in DATASETS[p['kind']]['fields']}
    for key in p['search']:
        fq = field_query(rows, p, key, r)
        if fq is not None:
            s.append((f'只在「{zh[key]}」里出现的关键词也能搜到', [['fill', '#q', fq]], state(rows, p, query=fq)))
    s.append(('没有匹配时显示提示、不留数据行', [['fill', '#q', 'zzqx无此记录']], state(rows, p, query='zzqx无此记录')))
    s.append(('清空关键词恢复全部', [['fill', '#q', 'zzqx'], ['fill', '#q', '']], state(rows, p)))
    return s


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


def run_driver(html: str, spec: dict, timeout: int=180, *, in_hall: bool=False):
    """考场用断网镜像，自检也可设 CLAUDE_PAGE_DRIVER=hall 走相同路径。"""
    scenarios = [{'name': s['name'], 'steps': s['steps']} for s in spec['scenarios']]
    payload = json.dumps({'html': html, 'data': spec['data'], 'scenarios': scenarios}).encode('utf-8')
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


def cell_text(v):
    return '' if v is None else str(v)


def compare(seen: dict, expect: dict, spec: dict):
    if seen.get('error'):
        return (False, seen['error'][:120])
    page = re.sub('\\s+', '', seen.get('page') or '')
    fields = DATASETS[spec['params']['kind']]['fields']
    by_id = {str(x['id']): x for x in spec['data']}
    want_cells = [[cell_text(by_id[i][k]) for k, _, _ in fields] for i in expect['ids']]
    heads = seen.get('heads') or []
    checks = [(seen.get('ids') == expect['ids'], '显示的行或顺序不对'), ([h[0] for h in heads] == [k for k, _, _ in fields] and all((zh in (h[1] or '') for h, (_, zh, _) in zip(heads, fields))), '表头的列、顺序或文字不对'), (seen.get('ids') != expect['ids'] or seen.get('cells') == want_cells, '格子里看得见的文字不对'), (page == expect['page'], f"#page 显示「{seen.get('page')}」，应为「{expect['page'].replace('/', ' / ')}」"), (bool(seen.get('empty')) == expect['empty'], '#empty 的显示不对'), (seen.get('prev_disabled') == expect['prev_disabled'] and seen.get('next_disabled') == expect['next_disabled'], '翻页按钮的 disabled 不对')]
    if expect['empty']:
        checks.append((EMPTY_TEXT in (seen.get('empty_text') or ''), '#empty 的文字不对'))
    bad = [why for ok, why in checks if not ok]
    return (not bad, '；'.join(bad))


def grade(text: str, spec: dict, driver=run_driver):
    html, clean = extract_html(text)
    if html is None:
        return (0.0, '没有找到网页代码。', False, {})
    try:
        seen = driver(html, spec)
    except Exception as e:
        raise RuntimeError(f'浏览器判分没跑起来：{e}') from e
    passed, notes = ({}, [])
    for s, got in zip(spec['scenarios'], seen['scenarios']):
        ok, why = compare(got, s['expect'], spec)
        passed[s['name']] = ok
        if not ok:
            notes.append(f"{s['name']}：{why}")
    score = sum(passed.values()) / len(spec['scenarios'])
    detail = '全部场景通过。' if not notes else f'过了 {sum(passed.values())}/{len(passed)} 个场景。没过的：' + '；'.join(notes)
    if not clean:
        detail += ' 另标格式问题（没有按要求只交一个 html 代码块），不扣分。'
    return (score, detail, clean, passed)



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if False else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
