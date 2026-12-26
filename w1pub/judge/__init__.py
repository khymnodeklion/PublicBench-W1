"""判卷入口。和考场一样：先剥掉答卷外层格式，再交给这道题自己的判法。"""
import asyncio
import importlib
import inspect
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from ._pre import as_json, extract, one_object


def untag(x):
    if isinstance(x, dict):
        if len(x) == 1:
            (k, v), = x.items()
            if k == "$F":
                return Fraction(v)
            if k == "$D":
                return Decimal(v)
            if k == "$S":
                return {untag(i) for i in v}
            if k == "$T":
                return tuple(untag(i) for i in v)
            if k == "$M":
                return {untag(a): untag(b) for a, b in v}
        return {k: untag(v) for k, v in x.items()}
    if isinstance(x, list):
        return [untag(v) for v in x]
    return x


def load(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    doc["cfg"] = untag(doc["cfg"])
    return doc


def check(doc, answers):
    """answers：本题每一轮考生的回答（单轮题就是一条）。返回 score / maximum / reason 等。"""
    if not isinstance(answers, list) or len(answers) != doc["turns"] + 1 or not all(isinstance(a, str) for a in answers):
        raise ValueError("答卷轮数不对")
    if not any(s.strip() for s in answers):
        return dict(score=0, maximum=100, reason="空白")
    response = doc["response"]
    clean, repaired = one_object(answers[-1]) if response == "json" else extract(answers[-1], response)
    if response == "json" and as_json(clean) is None:
        return dict(score=0, maximum=100, failure="format", reason="没有唯一可判的 JSON 对象")
    module = importlib.import_module(__name__ + "." + doc["family"])
    result = module.judge(clean, answers, doc["cfg"])
    if inspect.isawaitable(result):
        result = asyncio.run(result) if not _running() else result
    if repaired:
        result["format_repaired"] = True
    return {"maximum": 100, **result}


def _running():
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False
