"""难题样题「改掉的常识规则」（第 5 档，不交补丁）。原判卷要现场求出标准答案和证据组合，包里直接存。"""
from fractions import Fraction

from ._sp_common import read, same


def judge(clean, answers, cfg):
    ans, _clean = read(clean)
    target = cfg["target"]
    needed = set((r["type"], r["where"]) for r in target["findings"])
    n = len(needed)
    rows = ans.get("findings")
    rows = rows if isinstance(rows, list) else []
    for r in rows:
        if isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k].strip()
                                       for k in ("type", "where", "why")):
            needed.discard((r["type"].strip(), r["where"].strip()))
    hits = n - len(needed)
    extra = len(rows) - hits
    parts = {"定位": Fraction(40 * hits, n), "多报": -Fraction(40 * extra, n)}
    detail = [f"定位 {hits}/{n}"]
    if needed:
        detail.append(f"漏报或误判 {len(needed)} 项，涉及" + "、".join(sorted({k[0] for k in needed})))
    if extra:
        detail.append(f"错报或重复 {extra} 条")

    def count(field, weight, complete=False):
        want = target[field]
        got = ans.get(field)
        got = got if isinstance(got, dict) else {}
        wrong = [k for k, v in want.items()
                 if not same(got.get(k), v, cfg["tolerance"].get(field, {}).get(k, 0))]
        if wrong:
            detail.append(field + " 未通过 " + "、".join(wrong))
        return Fraction(weight * (len(want) - len(wrong)), len(want)) if not complete else weight * int(not wrong)

    parts["关键数字"] = count("fixed", 30)
    parts["重跑"] = count("next", 20)
    parts["回归"] = count("checks", 10, True)
    got = ans.get("evidence")
    report = set(cfg["report"])
    choices = [tuple(x) for x in cfg["choices"]]
    ok = isinstance(got, list) and all(type(i) is str and i in report for i in got)
    if ok:
        required = set.intersection(*(set(p) for p in choices))
        ok = required.issubset(got) and tuple(sorted(got)) in choices
    if not ok:
        parts = {k: v / 2 for k, v in parts.items()}
        detail.append("证据缺漏、重复、过多或不足以定案，得分减半")
    total = max(0, sum(parts.values()))
    if total == 0:
        parts["多报"] -= sum(parts.values())
    return dict(score=float(total), reason="，".join(detail) + "。", metrics={k: float(v) for k, v in parts.items()})
