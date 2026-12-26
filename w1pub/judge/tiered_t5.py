# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json
from functools import lru_cache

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

from . import tiered_t5_codec as codec
parse = codec.parse
def module(qid, part='problem'):
    return _CUR
def recompute(qid, materials):
    return _CUR.ANSWER
def _expected(qid, materials):
    return _CUR.ANSWER


def dump(x, **kw):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, **kw)


def _pair_set(value):
    if not isinstance(value, list):
        return None
    if all((isinstance(row, list) and len(row) == 2 for row in value)):
        value = [x for row in value for x in row]
    nums = [codec.num(x) for x in value]
    if len(nums) % 2 or None in nums or len(set(nums)) != len(nums):
        return None
    return {frozenset(p) for p in zip(nums[::2], nums[1::2])}


def matches(kind, v, w):
    if kind == '配':
        return _pair_set(v) == _pair_set(w)
    if kind == '例':
        return isinstance(v, list) and codec.same(v[:3], w[:3]) and matches('集', v[3:], w[3:])
    if kind == '集':
        nums = [codec.num(x) for x in v] if isinstance(v, list) else []
        return isinstance(v, list) and len(nums) == len(w) and (set(nums) == set(w))
    return codec.same(v, w)


@lru_cache(maxsize=96)
def _replay(qid, facts):
    return module(qid, 'grader').replay(json.loads(facts))


def judgement(text, spec):
    qid, data = (spec['id'], spec['data'])
    m = module(qid)
    expected = _replay(qid, dump(data))
    ans, clean = parse(text, expected)
    if ans is None:
        return (0.0, '没有有效的最终 JSON 对象。', False, dict.fromkeys(expected, False))
    checks = {k: matches(m.OUT[k][1], ans.get(k), w) for k, w in expected.items()}
    failed = [k for k, ok in checks.items() if not ok]
    msg = '需复核 ' + '、'.join(failed) + '。' + m.HINTS[data['level'] - 1][2] if failed else '结果全部正确。'
    if not clean:
        msg += ' 格式另记，不扣内容分。'
    return (sum(checks.values()) / len(checks), msg, clean, checks)



def judge(clean, answers, cfg):
    answer = cfg["spec"]["answer"]
    _use(cfg, {"ANSWER": answer, "replay": lambda data: answer})
    score, why, clean_fmt, fields = judgement(clean, {"id": cfg["spec"]["id"], "data": cfg["spec"]["data"]})
    return dict(score=score * 100, reason=why, metrics=fields)
