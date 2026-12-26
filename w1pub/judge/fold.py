# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。

def integers(x, n):
    return isinstance(x, list) and len(x) == n and all(type(i) is int for i in x)

def result(valid, why):
    return {"score": 0, "reason": why, "feasible": False}

def judge(clean, answers, cfg):
    from . import as_json
    answer = as_json(clean)
    totals, proof, links = cfg["totals"], cfg["proof"], cfg["links"]
    if not isinstance(answer, dict):
        return result(False, "未交折纸记录")
    receipt = answer.get("抽查")
    receipt = receipt if isinstance(receipt, dict) else {}
    passed = {}
    for field, name in links.items():
        value = receipt.get(name)
        typed = integers(value, 2) if name == "落点" else type(value) is int
        passed[field] = (type(answer.get(field)) is int and answer[field] == totals[field]
                         and typed and value == proof[name])
    score = sum((50 if k == "original" else 25) for k, v in passed.items() if v)
    why = "、".join(k + " 和" + links[k] for k, ok in passed.items() if not ok)
    return dict(score=score, reason="需复核 " + why if why else "抽查与总数一致", metrics=passed)
