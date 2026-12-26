# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from fractions import Fraction
import re
import json

class _Item:
    pass
_CUR = _Item()
def _use(cfg, extra=None):
    global _CUR
    _CUR = _Item()
    for k, v in cfg["attrs"].items():
        setattr(_CUR, k, v)
    for k, v in (extra or {}).items():
        setattr(_CUR, k, v)
    return _CUR

def module(qid):
    return _CUR


def _nonfinite(x):
    raise ValueError('nonfinite number')


def _integer(x):
    if len(x) > 80:
        raise ValueError('integer too long')
    return int(x)


def _decimal(x):
    if len(x) > 80:
        raise ValueError('number too long')
    parts = re.split('[eE]', x)
    if len(parts) > 1 and abs(int(parts[1])) > 12:
        raise ValueError('exponent out of range')
    return Fraction(x)


class _Pairs(list):
    """Keep duplicate JSON keys until deciding which object counts."""


class _IntToken(str):
    pass


class _DecimalToken(str):
    pass


class _ConstToken(str):
    pass


_MAX_RESPONSE_CHARS = 1000000


_START = re.compile('\\{\\s*(?:"|}|(?:\'[^\'\\r\\n]{1,120}\'|[\\w$-]+)\\s*:)|\\[\\s*(?=[\\[\\]{"\\-0-9]|true\\b|false\\b|null\\b)')


_FINAL_HINT = re.compile('(?i)(?:^|[;；。!?！？ \\t])(?:最终答案|答案|ANSWER)\\s*[:：]\\s*(?P<object>\\{)')


_JSON_FENCE = re.compile('^[ \\t]*\\x60{3,}[ \\t]*json[ \\t]*\\r?\\n(.*?)^[ \\t]*\\x60{3,}[ \\t]*(?:\\r?\\n|$)', re.IGNORECASE | re.MULTILINE | re.DOTALL)


def _bracket_ends(body):
    """Find syntactically balanced spans, even when the JSON values are broken."""
    closing = {'}': '{', ']': '['}
    stack = []
    ends = {}
    quoted = False
    escaped = False
    for i, c in enumerate(body):
        if quoted:
            if escaped:
                escaped = False
            elif c == '\\':
                escaped = True
            elif c == '"' or c in '\r\n':
                quoted = False
            continue
        if c == '"' and stack:
            quoted = True
        elif c in '{[':
            stack.append((c, i))
        elif c in closing:
            if stack and stack[-1][0] == closing[c]:
                _, start = stack.pop()
                ends[start] = i + 1
            elif stack:
                stack.clear()
    return ends


def _ensure_valid_members(root):
    work = [root]
    while work:
        item = work.pop()
        if isinstance(item, _Pairs):
            names = set()
            for name, value in item:
                if name in names:
                    raise ValueError('duplicate key')
                names.add(name)
                work.append(value)
        elif isinstance(item, list):
            work.extend(item)
        elif isinstance(item, _ConstToken):
            _nonfinite(item)


def _to_value(item):
    if isinstance(item, _Pairs):
        return {k: _to_value(v) for k, v in item}
    if isinstance(item, list):
        return [_to_value(v) for v in item]
    if isinstance(item, _IntToken):
        return _integer(item)
    if isinstance(item, _DecimalToken):
        return _decimal(item)
    return item


def parse(text, fields=None):
    if not isinstance(text, str) or len(text) > _MAX_RESPONSE_CHARS or (not text.strip()):
        return (None, False)
    allowed = None if fields is None else frozenset(fields)
    loose = json.JSONDecoder(object_pairs_hook=_Pairs, parse_int=_IntToken, parse_float=_DecimalToken, parse_constant=_ConstToken)
    malformed = False
    for fence in _JSON_FENCE.finditer(text):
        try:
            loose.decode(fence.group(1).strip())
        except (ValueError, OverflowError, RecursionError):
            malformed = True
    obj_count = 0
    eligible = None
    cursor = 0
    balanced = None
    while (candidate := _START.search(text, cursor)) is not None:
        i = candidate.start()
        try:
            value, end = loose.raw_decode(text, i)
        except (ValueError, OverflowError, RecursionError):
            malformed = True
            if balanced is None:
                balanced = _bracket_ends(text)
            if i in balanced:
                cursor = balanced[i]
            else:
                linebreak = text.find('\n', i)
                end = len(text) if linebreak < 0 else linebreak
                marker = _FINAL_HINT.search(text, i + 1, end)
                cursor = marker.start('object') if marker else end if linebreak < 0 else end + 1
            continue
        cursor = end
        if not isinstance(value, _Pairs):
            continue
        obj_count += 1
        if any((allowed is None or key in allowed for key, _ in value)):
            eligible = value
    if eligible is None:
        return (None, False)
    try:
        _ensure_valid_members(eligible)
        obj = {k: _to_value(v) for k, v in eligible if allowed is None or k in allowed}
    except (ValueError, OverflowError, RecursionError):
        return (None, False)
    unknown = any((allowed is not None and k not in allowed for k, _ in eligible))
    return (obj, not malformed and obj_count == 1 and (not unknown))


def num(v):
    if type(v) in (int, Fraction):
        return Fraction(v)
    if isinstance(v, str) and len(v) <= 100 and re.fullmatch('[+-]?\\d+(?:\\.\\d+)?(?:\\s*/\\s*[+-]?\\d+)?', v.strip()):
        try:
            raw = re.sub('\\s', '', v)
            if '/' in raw:
                a, b = map(int, raw.split('/'))
                return Fraction(a, b)
            return Fraction(raw)
        except (ValueError, ZeroDivisionError):
            pass
    return None


def same(v, w):
    if type(w) is int:
        return num(v) == w
    if isinstance(w, list):
        return isinstance(v, list) and len(v) == len(w) and all((same(a, b) for a, b in zip(v, w)))
    if isinstance(w, dict):
        return isinstance(v, dict) and v.keys() == w.keys() and all((same(v[k], w[k]) for k in w))
    return type(v) is type(w) and v == w


def _witness_values(v):
    if isinstance(v, dict):
        return {k: _witness_values(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_witness_values(x) for x in v]
    q = num(v)
    if q is not None and q.denominator == 1:
        return q.numerator
    return v


def judgement(text, spec):
    m = module(spec['id'])
    expected = spec['answer']
    ans, clean = parse(text, expected)
    if ans is None:
        return (0.0, '没有可判的最终 JSON 作答对象。', False, {})
    clean = clean and (not ans.keys() - expected.keys())
    checks = {}
    for k, w in expected.items():
        v = ans.get(k)
        if k in getattr(m, 'ID_FIELDS', ()) and isinstance(v, list):
            v = [str(x) if type(x) is int else x for x in v]
        if k not in ans:
            ok = False
        elif k in getattr(m, 'RAT', []):
            a, b = (num(v), num(w))
            ok = a is not None and b is not None and (a == b if isinstance(v, str) and '/' in v else abs(a - b) <= Fraction(1, 2000000))
        elif k in getattr(m, 'SETS', []):
            ok = isinstance(v, list) and len(v) == len(w)
            if ok:
                items = list(w)
                for item in v:
                    i = next((i for i, c in enumerate(items) if same(item, c)), None)
                    if i is None:
                        ok = False
                        break
                    items.pop(i)
        elif k in getattr(m, 'WITNESS', []):
            try:
                ok = bool(m.validate(k, _witness_values(v), spec['data'], expected))
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
                ok = False
        else:
            ok = same(v, w)
        checks[k] = ok
    for key, proof in getattr(m, 'REQUIRES', {}).items():
        if key in checks and (not checks.get(proof, False)):
            checks[key] = False
    weights = getattr(m, 'WEIGHTS', {})
    score = sum((weights.get(k, 1) for k, ok in checks.items() if ok)) / sum((weights.get(k, 1) for k in checks))
    why = {**m.OUT, **getattr(m, 'WHY', {})}
    failed = [f'{k}（{why[k]}）' for k, ok in checks.items() if not ok]
    detail = '需要复核：' + '；'.join(failed) + '。可先核对这条规则：' + m.HINTS[2] if failed else '结果全部正确。'
    if not clean:
        detail += ' 另标格式问题，不扣内容分。'
    return (score, detail, clean, checks)



def judge(clean, answers, cfg):
    extra = {}
    if cfg.get("witness"):
        from importlib import import_module
        extra["validate"] = import_module(__package__ + "." + cfg["witness"]).validate
    _use(cfg, extra)
    score, why, clean_fmt, fields = judgement(clean, cfg["spec"])
    why = why.replace("可先核对这条规则：", "")
    return dict(score=score * 100, reason=why, metrics=fields)
