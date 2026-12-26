# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import subprocess
import json
import os
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_refactor'


DUP_MIN_TOKENS, DUP_MIN_TIMES = (7, 3)


PUNCT = sorted(['>>>=', '...', '===', '!==', '**=', '<<=', '>>=', '>>>', '&&=', '||=', '??=', '=>', '==', '!=', '<=', '>=', '&&', '||', '??', '?.', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '**', '<<', '>>'], key=len, reverse=True)


REGEX_PREV = {'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete', 'void', 'throw', 'instanceof', 'yield', 'await'}


CONTROL = {'if', 'for', 'while', 'switch', 'catch', 'with', 'function', 'return', 'typeof', 'new', 'await', 'else'}


ID_RE = re.compile('[A-Za-z_$\\u0080-\uffff][\\w$\\u0080-\uffff]*')


NUM_RE = re.compile('(?:0[xXbBoO][0-9a-fA-F_]+|(?:\\d[\\d_]*\\.?[\\d_]*|\\.\\d[\\d_]*)(?:[eE][+-]?\\d+)?)n?')


def tokenize(src):
    """返回 [(类型, 文本, 行号)]。注释不算；字符串、模板字符串、正则各算一个。"""
    toks, i, n, line = ([], 0, len(src), 1)

    def skip_string(j, q):
        j += 1
        while j < n and src[j] != q:
            if src[j] == '\\':
                j += 1
            elif src[j] == '\n':
                break
            j += 1
        return j + 1

    def skip_template(j):
        j += 1
        while j < n:
            c = src[j]
            if c == '\\':
                j += 2
                continue
            if c == '`':
                return j + 1
            if src.startswith('${', j):
                j, depth = (j + 2, 1)
                while j < n and depth:
                    c = src[j]
                    if c in '\'"':
                        j = skip_string(j, c)
                        continue
                    if c == '`':
                        j = skip_template(j)
                        continue
                    depth += c == '{'
                    depth -= c == '}'
                    j += 1
                continue
            j += 1
        return j
    while i < n:
        c = src[i]
        if c == '\n':
            line += 1
            i += 1
            continue
        if c.isspace():
            i += 1
            continue
        if src.startswith('//', i):
            j = src.find('\n', i)
            i = n if j < 0 else j
            continue
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            line += src.count('\n', i, j)
            i = j
            continue
        start, start_line = (i, line)
        if c in '\'"':
            i = skip_string(i, c)
            kind = 'str'
        elif c == '`':
            i = skip_template(i)
            kind = 'str'
        elif c == '/' and (not toks or (toks[-1][0] == 'punct' and toks[-1][1] not in (')', ']', '}')) or (toks[-1][0] == 'id' and toks[-1][1] in REGEX_PREV)):
            j, in_class = (i + 1, False)
            while j < n and src[j] != '\n':
                if src[j] == '\\':
                    j += 2
                    continue
                if src[j] == '[':
                    in_class = True
                elif src[j] == ']':
                    in_class = False
                elif src[j] == '/' and (not in_class):
                    break
                j += 1
            j += 1
            while j < n and src[j].isalnum():
                j += 1
            i, kind = (j, 'regex')
        elif (m := NUM_RE.match(src, i)) and (c.isdigit() or (c == '.' and i + 1 < n and src[i + 1].isdigit())):
            i, kind = (m.end(), 'num')
        elif (m := ID_RE.match(src, i)):
            i, kind = (m.end(), 'id')
        else:
            p = next((p for p in PUNCT if src.startswith(p, i)), c)
            i += len(p)
            kind = 'punct'
        text = src[start:i]
        line += text.count('\n')
        toks.append((kind, text, start_line))
    return toks


def _match(toks, k, open_, close):
    depth = 0
    for j in range(k, len(toks)):
        if toks[j][1] == open_:
            depth += 1
        elif toks[j][1] == close:
            depth -= 1
            if depth == 0:
                return j
    return None


def function_bodies(toks):
    """找出所有函数体 { ... } 的 (起, 止) 下标：function 声明/表达式、箭头函数的块体、对象和类里的方法简写。"""
    bodies = []
    for k, (kind, text, _) in enumerate(toks):
        start = None
        if kind == 'id' and text == 'function':
            j = next((j for j in range(k + 1, len(toks)) if toks[j][1] == '('), None)
            close = _match(toks, j, '(', ')') if j is not None else None
            if close is not None and close + 1 < len(toks) and (toks[close + 1][1] == '{'):
                start = close + 1
        elif text == '=>' and k + 1 < len(toks) and (toks[k + 1][1] == '{'):
            start = k + 1
        elif kind == 'id' and text not in CONTROL and (k + 1 < len(toks)) and (toks[k + 1][1] == '(') and (k == 0 or toks[k - 1][1] not in ('.', 'function', '?.')):
            close = _match(toks, k + 1, '(', ')')
            if close is not None and close + 1 < len(toks) and (toks[close + 1][1] == '{') and (k == 0 or toks[k - 1][1] in ('{', '}', ',', ';', 'static', 'async', 'get', 'set', '*')):
                start = close + 1
        if start is not None:
            end = _match(toks, start, '{', '}')
            if end is not None:
                bodies.append((k, end))
        elif text == '=>' and k + 1 < len(toks):
            bodies.append((k, _expr_end(toks, k + 1)))
    return bodies


OPERAND_END = {')', ']', '}'}


def _asi_break(toks, j):
    """j 处换了行，上一个记号能结束一个值、这个记号又开始一个值：按自动补分号的规矩算新的一句。"""
    if j == 0 or j >= len(toks) or toks[j][2] <= toks[j - 1][2]:
        return False
    prev_kind, prev, t = (toks[j - 1][0], toks[j - 1][1], toks[j][1])
    ends_value = prev_kind in ('id', 'num', 'str', 'regex') or prev in OPERAND_END or prev in ('++', '--')
    starts_value = toks[j][0] in ('id', 'num', 'str', 'regex') and t not in ('in', 'instanceof', 'of')
    return ends_value and (starts_value or t in ('++', '--'))


def _expr_end(toks, k):
    """从 k 开始的表达式在哪个下标结束：遇到同层的 , ; 或者把层数关到负数的右括号就停。
    不写分号时按 JavaScript 自动补分号的规矩：同层换行后，上一个记号能结束一个值、下一个记号又开始一个值，就算新的一句。"""
    depth = 0
    for j in range(k, len(toks)):
        t = toks[j][1]
        if depth == 0 and j > k and _asi_break(toks, j):
            return j - 1
        if t in ('(', '[', '{'):
            depth += 1
        elif t in (')', ']', '}'):
            if depth == 0:
                return j - 1
            depth -= 1
        elif t in (',', ';') and depth == 0:
            return j - 1
    return len(toks) - 1


DECL = {'let', 'const', 'var'}


def local_names(toks):
    """自己声明的变量名和参数名（let/const/var 后面的名字、函数和箭头的参数、catch 的参数）。算重复时这些名字只看位置不看拼写。"""
    names = set()
    for k, (kind, text, _) in enumerate(toks):
        if kind == 'id' and text in DECL and (k + 1 < len(toks)) and (toks[k + 1][0] == 'id'):
            names.add(toks[k + 1][1])
        if text == '(' and k > 0 and (toks[k - 1][1] in ('function', 'catch') or toks[k - 1][0] == 'id'):
            close = _match(toks, k, '(', ')')
            if close is None:
                continue
            after = toks[close + 1][1] if close + 1 < len(toks) else ''
            if toks[k - 1][1] in ('function', 'catch') or (after == '{' and toks[k - 1][1] not in CONTROL):
                for j in range(k + 1, close):
                    if toks[j][0] == 'id' and toks[j - 1][1] in ('(', ','):
                        names.add(toks[j][1])
        if text == '=>' and k > 0:
            if toks[k - 1][0] == 'id':
                names.add(toks[k - 1][1])
            elif toks[k - 1][1] == ')':
                depth = 0
                for j in range(k - 1, -1, -1):
                    depth += toks[j][1] == ')'
                    depth -= toks[j][1] == '('
                    if depth == 0:
                        for q in range(j + 1, k - 1):
                            if toks[q][0] == 'id' and toks[q - 1][1] in ('(', ',', '[', '{'):
                                names.add(toks[q][1])
                        break
    return names


ASSIGN = {'=', '+=', '-=', '*=', '/=', '%=', 'return'}


def counted(stmt):
    """算重复时只看“做事”的句子：带赋值或 return，或以 if/while/return 开头；不看 for 头和数据表那种 键: 值。"""
    if len(stmt) < DUP_MIN_TOKENS or stmt[0] == 'for':
        return False
    if ':' in stmt and '?' not in stmt:
        return False
    return bool(ASSIGN & set(stmt)) or stmt[0] in ('if', 'while', 'return')


def duplicates(toks):
    """按 ; { } 切成句子，数字和字符串一律看成同一个记号，自己声明的变量名只看位置（换个名字不算不同）；
    至少 7 个记号、做事的、出现 3 次及以上的句子算一处重复。"""
    seen, cur, local = ({}, [], local_names(toks))
    toks = toks + [('punct', ';', 0)]
    for k, (kind, text, _) in enumerate(toks):
        if cur and _asi_break(toks, k):
            if counted([w for w, _ in cur]):
                pos = {}
                key = ' '.join((pos.setdefault(w, f'v{len(pos)}') if is_local else w for w, is_local in cur))
                seen[key] = seen.get(key, 0) + 1
            cur = []
        if text in (';', '{', '}'):
            if counted([w for w, _ in cur]):
                pos = {}
                key = ' '.join((pos.setdefault(w, f'v{len(pos)}') if is_local else w for w, is_local in cur))
                seen[key] = seen.get(key, 0) + 1
            cur = []
        else:
            is_local = kind == 'id' and text in local and (toks[k - 1][1] not in ('.', '?.')) and (toks[k + 1][1] != '(')
            cur.append(({'num': 'NUM', 'str': 'STR', 'regex': 'STR'}.get(kind, text), is_local))
    return sorted((k for k, v in seen.items() if v >= DUP_MIN_TIMES))


def structure(src):
    toks = tokenize(src)
    bodies = function_bodies(toks)
    longest = max((e - s + 1 for s, e in bodies), default=len(toks))
    return {'tokens': len(toks), 'longest': longest, 'functions': len(bodies), 'dups': duplicates(toks)}


EXTRA_JOB = lambda: {}


def run_driver(job: dict, timeout: int=180, *, in_hall: bool=False):
    """调用 driver.cjs，任务走标准输入。考场用断网的浏览器镜像里的 node（in_hall=True，或环境变量 CLAUDE_PAGE_DRIVER=hall）；
    其他情况用 CLAUDE_PAGE_DRIVER 给的命令前缀（默认 node）。和网页题的接法相同。"""
    payload = json.dumps({**job, **EXTRA_JOB()}, ensure_ascii=False).encode('utf-8')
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


def extract_code(text):
    """取最后一个 javascript/js 代码块；没有代码块而整份像代码时取整份。返回 (代码, 格式是否干净)。"""
    if not isinstance(text, str):
        return (None, False)
    blocks = re.findall('```(?:javascript|js|JavaScript|JS)?[ \\t]*\\n(.*?)```', text, re.S)
    if blocks:
        code = blocks[-1]
        clean = len(blocks) == 1 and text.strip().startswith('```') and text.strip().endswith('```')
        return (code, clean)
    if 'function settle' in text:
        return (text, False)
    return (None, False)


def grade(text: str, spec: dict, driver=run_driver):
    """返回 (score, detail, format_clean, passed_by_group)。"""
    code, clean = extract_code(text)
    if not code or 'settle' not in code:
        return (0.0, '没有找到含 settle 的代码', False, {})
    st = structure(code)
    s_func = st['longest'] <= spec['func_limit']
    s_size = not st['dups']
    res = driver({'original': spec['original'], 'submitted': code, 'groups': spec['groups']})
    passed = {name: bool(g['pass']) for name, g in res['groups'].items()}
    behavior = sum(passed.values()) / len(passed)
    shape = (s_func + s_size) / 2
    score = behavior * shape
    bad = [n for n, ok in passed.items() if not ok]
    detail = f"行为 {sum(passed.values())}/{len(passed)} 组；最长函数 {st['longest']} 个词法单元（上限 {spec['func_limit']}）{('过' if s_func else '不过')}；重复代码 {len(st['dups'])} 处{('过' if s_size else '不过')}；得分 {score:.3f}。"
    if st['dups']:
        detail += ' 重复的句子如：' + st['dups'][0][:80] + '。'
    if res.get('error'):
        detail += ' ' + res['error']
    if bad:
        first = res['groups'][bad[0]].get('diff')
        detail += ' 没过的组：' + '、'.join(bad) + '。'
        if first:
            detail += f" 例：输入 {first['input'][:120]}，应为 {first['want'][:120]}，实为 {first['got'][:120]}。"
    return (score, detail, clean, passed)



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if False else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
