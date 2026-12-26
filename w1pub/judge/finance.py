# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import dataclass
from fractions import Fraction
from decimal import Decimal
from decimal import InvalidOperation
import json


@dataclass
class Result:
    parts: dict
    detail: str
    clean_format: bool

    @property
    def total(self):
        return sum(self.parts.values(), Fraction(0))


def extract(text):

    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError('同一对象含重名字段')
        return result

    def no_constant(value):
        raise ValueError('JSON 含非有限常量')
    if not isinstance(text, str) or len(text) > 600000:
        return ({}, False)
    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_float=Decimal, parse_constant=no_constant)
    answer_keys = ('findings', 'fixed', 'next', 'patch')
    text = text.strip()
    pos, last = (0, ({}, False))
    while (start := text.find('{', pos)) >= 0:
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        except (ValueError, RecursionError, InvalidOperation):
            try:
                invalid, pos = json.JSONDecoder().raw_decode(text, start)
            except (ValueError, RecursionError):
                pos = start + 1
            else:
                if any((k in invalid for k in answer_keys)):
                    last = ({}, False)
            continue
        if isinstance(obj, dict) and any((k in obj for k in answer_keys)):
            last = (obj, start == 0 and end == len(text))
        pos = end
    return last


def numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        n = Decimal(str(value).strip())
    except (ValueError, InvalidOperation):
        return None
    return n if n.is_finite() else None



from decimal import Decimal as _Dec
from fractions import Fraction as _Fr

def _repair(site, rule, cfg):
    if not isinstance(rule, str):
        return None
    rule = rule.strip().lower()
    stage, _, tail = site.partition("/")
    key = tail.split("/")[-1]
    if stage == "P":
        pair = rule.split("/")
        if len(pair) in (1, 2) and all(c in cfg["policies"][key] for c in pair):
            return pair[0] if len(set(pair)) == 1 else rule
    elif stage == "J":
        if rule in ("source", "skip", "double", "transpose", "negative", "plus100") or (rule == "account" and key in cfg["other_debit"]):
            return rule
    elif stage == "E" and rule in ("full", "skip"):
        return rule
    elif stage == "R" and rule in {
        "CF_AR": ("standard", "reverse"), "CF_AP": ("standard", "reverse"),
        "CF_DEP": ("standard", "reverse"), "PL_COST": ("standard", "omit_dep"),
        "PL_SALES_W": ("standard", "yuan", "early"),
    }[key]:
        return rule
    return None

def _findings(obj, cfg):
    sites, truth = cfg["sites"], set(cfg["truth"])
    items = obj.get("findings", [])
    items = items if isinstance(items, list) else [None]
    aliases = {"entry": "录入", "policy": "口径", "display": "显示", "elimination": "抵销", "抵消": "抵销"}
    matches, changes, claimed = set(), {}, set()
    extra, invalid_rule = 0, False
    for item in items:
        if not isinstance(item, dict):
            extra += 1
            invalid_rule = True
            continue
        site = str(item.get("location", "")).strip().upper()
        kind = str(item.get("type", "")).strip().lower()
        reason = item.get("reason")
        valid = site in sites and site not in claimed and aliases.get(kind, kind) == sites[site]
        valid = valid and isinstance(reason, str) and bool(reason.strip())
        if valid and site in truth:
            matches.add(site)
        else:
            extra += 1
        if valid and (value := _repair(site, item.get("rule"), cfg)) is not None:
            changes[site] = value
        else:
            invalid_rule = True
        claimed.add(site)
    missing = sorted(truth - matches)
    return (_Fr(40 * max(0, len(matches) - extra), len(truth)), missing, extra, changes, invalid_rule)

def _numeric_part(obj, key, keys, expected, weight):
    values = obj.get(key)
    values = values if isinstance(values, dict) else {}
    missed = [k for k in keys if numeric(values.get(k)) != numeric(expected[k])]
    return _Fr(weight * (len(keys) - len(missed)), len(keys)), missed

def judge(clean, answers, cfg):
    obj, clean_fmt = extract(clean)
    found, missing, extra, changes, invalid = _findings(obj, cfg)
    now, bad_now = _numeric_part(obj, "fixed", cfg["keys"][0], cfg["want"][0], 30)
    later, bad_later = _numeric_part(obj, "next", cfg["keys"][1], cfg["want"][1], 20)
    regression = 0
    if changes and not invalid and not extra and not (cfg.get("edition") == 2 and missing):
        # 原判卷在隐藏账本上重跑改过的规则；包里只存能过的改法组合。第二版还要求一处不漏。
        if any(changes == p for p in cfg["passing"]):
            regression = 10
    parts = {"findings": found, "fixed": now, "next": later, "regression": regression}
    detail = [f"定位 {float(found):g}/40，当期 {float(now):g}/30，次期 {float(later):g}/20，回归 {regression}/10。"]
    if missing:
        detail.append("漏报 " + "、".join(missing) + "。")
    if extra:
        detail.append(f"多报或无效 {extra} 条。")
    for label, bad in (("当期", bad_now), ("次期", bad_later)):
        if bad:
            detail.append(label + "未对上 " + "、".join(bad) + "。")
    total = sum(parts.values(), _Fr(0))
    return dict(score=float(total), reason="".join(detail), metrics={k: float(v) for k, v in parts.items()})
