"""难题样题「从结果反推业务设定」（第 4 档，不交补丁）。原判卷要从题面反推出档案，包里直接存反推结果。"""
from itertools import product

from ._sp_common import read, same

STYLES = tuple(product(("first", "last"), ("floor", "near", "ceil"), ("line", "sum")))


def entry(text):
    if not isinstance(text, str):
        raise ValueError
    m, r, c, order, rounding, timing = (s.strip() for s in text.split("/"))
    m, r, c = int(m), int(r), int(c)
    if not (1 <= m <= 12 and 13 <= r <= 27 and 10 <= c <= 39 and (order, rounding, timing) in STYLES):
        raise ValueError
    return m, r, c, order, rounding, timing


def judge(clean, answers, cfg):
    ans, _clean = read(clean)
    versions = [tuple(v) for v in cfg["versions"]]
    critical = cfg["critical"]
    proofs = [tuple(p) for p in cfg["proofs"]]
    todo = set(versions)
    rows = ans.get("findings")
    rows = rows if isinstance(rows, list) else []
    for row in rows:
        if (isinstance(row, dict) and row.get("type") == "合同"
                and isinstance(row.get("why"), str) and row["why"].strip()):
            try:
                todo.discard(entry(row.get("where")))
            except ValueError:
                pass
    hits = len(versions) - len(todo)
    extra = len(rows) - hits
    complete = not todo and not extra
    proof = ans.get("evidence")
    valid = (isinstance(proof, list) and len(proof) == len(proofs[0])
             and all(type(i) is int for i in proof) and set(critical) <= set(proof)
             and tuple(sorted(proof)) in proofs)
    scale = 1 if valid else .5
    unit = 40 / len(versions)
    parts = {"定位": scale*unit*hits, "多报": -unit*extra, "关键数字": 0, "重跑": 0, "回归": 0}
    detail = [f"档案命中 {hits} 条"]
    if not complete:
        detail.append(f"漏报或误判 {len(todo)} 条，多报或无效 {extra} 条")
    if not valid:
        detail.append("凭证未达最少且充分的要求，正分减半")

    def count(key, required, weight, all_or_nothing=False):
        got = ans.get(key)
        got = got if isinstance(got, dict) else {}
        right = sum(same(got.get(k), v) for k, v in required.items())
        if right < len(required):
            detail.append(f"{key} 有 {len(required)-right} 笔未通过")
        return scale*weight*(int(right == len(required)) if all_or_nothing else right/len(required))

    *target, controls = cfg["replayed"]
    parts["关键数字"] = count("fixed", target[0], 30)
    if complete:
        parts["重跑"] = count("next", target[1], 20)
        parts["回归"] = count("checks", controls, 10, True)
    else:
        detail.append("档案未通过，重跑和回归不计")
    parts["多报"] = max(parts["多报"], -sum(v for k, v in parts.items() if k != "多报"))
    score = float(max(0, sum(parts.values())))
    return dict(score=score, reason="，".join(detail) + "。", metrics=parts)
