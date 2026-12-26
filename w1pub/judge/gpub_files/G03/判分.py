# G03 限量券超发复盘 判分程序。只用 Python 标准库。
# 用法：python -B -X utf8 判分.py 答卷.json   退出码 0 判完，1 拒收，2 判卷故障
# ---- 共用：严格读答卷（只用标准库）----
import json, sys

class Reject(Exception):
    pass

def _no_dup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise Reject("同一个对象里键「%s」写了两次" % k)
        d[k] = v
    return d

def _bad_const(x):
    raise Reject("答卷里有 NaN 或无穷大")

def load_answer(path, max_bytes):
    try:
        raw = open(path, "rb").read()
    except OSError as e:
        raise RuntimeError("读不到答卷文件：%s" % e)  # 考场的问题，不算考生拒收
    if len(raw) > max_bytes:
        raise Reject("答卷太大（%d 字节，上限 %d）" % (len(raw), max_bytes))
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Reject("答卷不是 UTF-8 编码")
    if not text.strip():
        raise Reject("答卷是空的")
    try:
        obj = json.loads(text, object_pairs_hook=_no_dup, parse_constant=_bad_const)
    except Reject:
        raise
    except ValueError as e:
        raise Reject("答卷不是合法的 JSON：%s" % e)
    if not isinstance(obj, dict):
        raise Reject("答卷最外层必须是一个 JSON 对象")
    return obj

def need_keys(obj, keys, where="答卷"):
    ks = set(obj.keys())
    miss = [k for k in keys if k not in ks]
    extra = [k for k in obj if k not in keys]
    if miss:
        raise Reject("%s缺少键：%s" % (where, "、".join(miss)))
    if extra:
        raise Reject("%s有不认识的键：%s" % (where, "、".join(map(str, extra))))

def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)

class Fmt(str):
    """这一问的格式没按提交说明写（不是答错）。"""

class _Missing:
    def __repr__(self):
        return "（没答）"

MISSING = _Missing()
QKEYS = ["第1问", "第2问", "第3问", "第4问", "第5问"]

def fmt_join(*parts):
    """拼接说明：只要有一段是格式问题，整句算格式问题。"""
    s = "".join(str(p) for p in parts)
    return Fmt(s) if any(isinstance(p, Fmt) for p in parts) else s

def label(items, missing, nulls=()):
    out = []
    for it in items:
        why = it["说明"]
        if it["项"] in missing:
            got, kind, why = 0, "没答", "没答：答卷里没有「%s」这个键" % it["项"]
        elif it["项"] in nulls:
            got, kind, why = 0, "没答", "没答：「%s」写的是 null" % it["项"]
        elif it["得"] == it["满"]:
            got, kind, why = it["得"], "对", str(why)
        elif isinstance(why, Fmt):
            got, kind, why = 0, "格式不对", "格式不对（没按提交说明写）：" + str(why)
        else:
            got, kind, why = 0, "答错", "答错：" + str(why)
        out.append({"项": it["项"], "得": got, "满": it["满"], "类别": kind, "说明": why})
    return out

def emit(qid, items, notes=()):
    out = {"题号": qid, "状态": "已判", "得分": sum(i["得"] for i in items),
           "满分": sum(i["满"] for i in items), "明细": items}
    if notes:
        out["提醒"] = list(notes)
    print(json.dumps(out, ensure_ascii=False))

def main_wrapper(qid, grade, max_bytes=8192):
    if len(sys.argv) != 2:
        print(json.dumps({"题号": qid, "状态": "判卷故障", "说明": "用法：python -B -X utf8 判分.py 答卷.json"}, ensure_ascii=False))
        sys.exit(2)
    try:
        ans = load_answer(sys.argv[1], max_bytes)
        missing = [k for k in QKEYS if k not in ans]
        extra = [k for k in ans if k not in QKEYS]
        if len(missing) == len(QKEYS):
            raise Reject("答卷里一问也没有，键名要用「第1问」到「第5问」")
        notes = []
        if extra:
            notes.append("答卷里有不认识的键：%s。这些键没有判，也不扣分" % "、".join(map(str, extra)))
            for k in extra:
                del ans[k]
        for k in missing:
            ans[k] = MISSING
        nulls = [k for k in QKEYS if k in ans and ans[k] is None]
        items = label(grade(ans), missing, nulls)
    except Reject as e:
        print(json.dumps({"题号": qid, "状态": "拒收", "得分": 0, "满分": 100,
                          "说明": "整份拒收（答卷整体读不了，没按提交说明写）：" + str(e)}, ensure_ascii=False))
        sys.exit(1)
    except Exception as e:  # 判分程序自己的错，不算考生零分
        import traceback
        print(json.dumps({"题号": qid, "状态": "判卷故障", "说明": "%s: %s" % (type(e).__name__, e),
                          "位置": traceback.format_exc()[-600:]}, ensure_ascii=False))
        sys.exit(2)
    emit(qid, items, notes)
    sys.exit(0)
# ---- 共用部分结束 ----
NAMES = "甲乙丙丁戊"
OUT_P = ("发券", "缓存抢光", "库存抢光")
OUT_V = ("发券", "抢光")

def start(S0=2, C0=2):
    return {"S": S0, "C": C0, "L": None,
            "pc": {n: 1 for n in NAMES}, "c": {"甲": None, "乙": None},
            "s": {"甲": None, "乙": None, "丙": None, "丁": None},
            "out": {n: None for n in NAMES}, "snap": None}

def clone(st):
    return {"S": st["S"], "C": st["C"], "L": st["L"], "pc": dict(st["pc"]),
            "c": dict(st["c"]), "s": dict(st["s"]), "out": dict(st["out"]), "snap": st["snap"]}

def can_move(st, n):
    if st["out"][n] is not None:
        return False
    if n in "丙丁" and st["pc"][n] == 1 and st["L"] is not None:
        return False
    return True

def move(st, n, mode="v14"):
    """mode: v14 = 事故当天的流程；fix = 第 6 步改成 C<-S；v13 = 旧 wiki 的流程。返回新状态，不合法返回 None。"""
    if not can_move(st, n):
        return None
    st = clone(st)
    pc = st["pc"][n]
    if n in "甲乙":
        if pc == 1:
            st["c"][n] = st["C"]
        elif pc == 2:
            if st["c"][n] <= 0:
                st["out"][n] = "缓存抢光"; return st
        elif pc == 3:
            st["s"][n] = st["S"]
        elif pc == 4:
            if st["s"][n] <= 0:
                if mode != "v13":
                    st["C"] = 0
                st["out"][n] = "库存抢光"; return st
        elif pc == 5:
            st["S"] = st["s"][n] - 1
        elif pc == 6:
            st["C"] = st["S"] if mode == "fix" else st["c"][n] - 1
        elif pc == 7:
            st["out"][n] = "发券"; return st
    elif n == "丙":
        if pc == 1:
            st["L"] = "丙"
        elif pc == 2:
            st["s"]["丙"] = st["S"]
        elif pc == 3:
            if st["s"]["丙"] <= 0:
                st["L"] = None; st["out"]["丙"] = "抢光"; return st
        elif pc == 4:
            st["S"] = st["s"]["丙"] - 1
        elif pc == 5:
            st["C"] = st["S"]
        elif pc == 6:
            st["L"] = None; st["out"]["丙"] = "发券"; return st
    elif n == "丁":
        if pc == 1:
            st["L"] = "丁"
        elif pc == 2:
            st["s"]["丁"] = st["S"]
        elif pc == 3:
            st["S"] = st["s"]["丁"] + 1
        elif pc == 4:
            st["C"] = st["C"] + 1
        elif pc == 5:
            st["L"] = None; st["out"]["丁"] = "完成"; return st
    elif n == "戊":
        st["snap"] = (st["S"], st["C"]); st["out"]["戊"] = "完成"; return st
    st["pc"][n] = pc + 1
    return st

def finished(st):
    return all(st["out"][n] is not None for n in NAMES)

def observe(st):
    o = st["out"]
    return (o["甲"], o["乙"], o["丙"], st["S"], st["C"], st["snap"])

SEPS = set(" ,，、→-\t")

def parse_schedule(text):
    """把顺序字符串变成程序名列表；有不认识的字返回 (None, 原因)。"""
    if not isinstance(text, str):
        return None, Fmt("执行顺序要写成字符串")
    if len(text) > 400:
        return None, Fmt("执行顺序太长（超过 400 个字符）")
    seq = []
    for ch in text:
        if ch in SEPS:
            continue
        if ch not in NAMES:
            return None, Fmt("执行顺序里有不认识的字「%s」" % ch)
        seq.append(ch)
    if not seq:
        return None, Fmt("执行顺序是空的")
    return seq, ""

def run(seq, mode="v14", S0=2, C0=2):
    """按顺序跑。返回 (终态, None) 或 (None, 原因)。"""
    st = start(S0, C0)
    for i, n in enumerate(seq, 1):
        if st["out"][n] is not None:
            return None, "第 %d 个字让「%s」走一步，可它已经结束了" % (i, n)
        if n in "丙丁" and st["pc"][n] == 1 and st["L"] is not None:
            return None, "第 %d 个字让「%s」加锁，可锁正被「%s」拿着" % (i, n, st["L"])
        st = move(st, n, mode)
    if not finished(st):
        left = "、".join(n for n in NAMES if st["out"][n] is None)
        return None, "顺序写完时还有程序没结束：%s" % left
    return st, None
# ---- G03 判分 ----
QID = "G03"
TARGET = {
    "第2问": ("缓存抢光", "发券", "发券", 2, 0, (0, 1)),
    "第3问": ("发券", "库存抢光", "发券", 2, 2, (2, 0)),
    "稿A": ("库存抢光", "发券", "发券", 1, 0, (0, 2)),
}
Q1_SCHED = "乙乙丙丙丙丙丙甲甲甲甲丙丁丁甲甲甲乙戊丁丁乙丁"
FIX_MAX = 1

def describe(o):
    return "甲%s、乙%s、丙%s，S=%d、C=%d，戊记下 S=%d、C=%d" % (o[0], o[1], o[2], o[3], o[4], o[5][0], o[5][1])

def check_sched(text, target, mode="v14"):
    seq, why = parse_schedule(text)
    if seq is None:
        return False, why
    st, why = run(seq, mode)
    if st is None:
        return False, why
    o = observe(st)
    if o != target:
        return False, "按这个顺序跑出来是：" + describe(o) + "，和记录不一样"
    return True, "顺序合法，跑出来和记录完全一样"

def grade(ans):
    need_keys(ans, ["第1问", "第2问", "第3问", "第4问", "第5问"])
    items = []
    # 第 1 问
    a = ans["第1问"]
    st, _ = run(list(Q1_SCHED), "v14")
    truth = observe(st)
    ok, why = False, ""
    if not isinstance(a, dict):
        why = Fmt("第 1 问要写成对象")
    elif set(a.keys()) != {"甲", "乙", "丙", "S", "C", "戊"}:
        why = Fmt("第 1 问的键必须正好是 甲、乙、丙、S、C、戊")
    elif a["甲"] not in OUT_P or a["乙"] not in OUT_P or a["丙"] not in OUT_V:
        why = Fmt("第 1 问的结果写法不对（甲乙只能是 发券/缓存抢光/库存抢光，丙只能是 发券/抢光）")
    elif not (is_int(a["S"]) and is_int(a["C"]) and isinstance(a["戊"], list) and len(a["戊"]) == 2
              and all(is_int(x) for x in a["戊"])):
        why = Fmt("第 1 问的 S、C 要写整数，戊要写两个整数的数组")
    else:
        got = (a["甲"], a["乙"], a["丙"], a["S"], a["C"], tuple(a["戊"]))
        if got == truth:
            ok, why = True, "全部对"
        else:
            bad = [n for n, x, y in zip(("甲", "乙", "丙", "S", "C", "戊"), got, truth) if x != y]
            why = "这几项不对：" + "、".join(bad)
    items.append({"项": "第1问", "得": 15 if ok else 0, "满": 15, "说明": why})
    # 第 2、3 问
    for q, full in (("第2问", 20), ("第3问", 25)):
        ok, why = check_sched(ans[q], TARGET[q])
        items.append({"项": q, "得": full if ok else 0, "满": full, "说明": why})
    # 第 4 问
    a = ans["第4问"]
    if not isinstance(a, dict) or set(a.keys()) != {"稿A", "稿B"}:
        ok, why = False, Fmt("第 4 问要写成对象，键正好是 稿A、稿B")
    else:
        okA, whyA = (False, "稿A 写了「不可能」，其实能发生") if a["稿A"] == "不可能" else check_sched(a["稿A"], TARGET["稿A"])
        if a["稿B"] == "不可能":
            okB, whyB = True, "稿B 判断对"
        elif isinstance(a["稿B"], str):
            okB, whyB = False, fmt_join("稿B 其实不可能发生，", check_sched(a["稿B"], ("库存抢光", "发券", "发券", 1, 0, (2, 1)))[1])
        else:
            okB, whyB = False, Fmt("稿B 要写执行顺序字符串或「不可能」")
        ok = okA and okB
        why = fmt_join("稿A：", whyA, "；", "稿B：", whyB)
    items.append({"项": "第4问", "得": 20 if ok else 0, "满": 20, "说明": why})
    # 第 5 问
    a = ans["第5问"]
    if not isinstance(a, dict) or set(a.keys()) != {"最多", "顺序"}:
        ok, why = False, Fmt("第 5 问要写成对象，键正好是 最多、顺序")
    elif not is_int(a["最多"]):
        ok, why = False, Fmt("第 5 问的「最多」要写整数")
    elif a["最多"] != FIX_MAX:
        ok, why = False, "修复后 C 比 S 最多大几，这个数不对"
        seq, w = parse_schedule(a["顺序"])
        if seq is not None:
            st, w = run(seq, "fix")
            if st is not None:
                why += "（你给的顺序跑完是 C−S=%d）" % (st["C"] - st["S"])
    else:
        seq, w = parse_schedule(a["顺序"])
        if seq is None:
            ok, why = False, fmt_join("数对了，但", w)
        else:
            st, w = run(seq, "fix")
            if st is None:
                ok, why = False, "数对了，但顺序不合法：" + w
            elif st["C"] - st["S"] != FIX_MAX:
                ok, why = False, "数对了，但这个顺序在修复后的流程里跑完 C−S=%d，没达到" % (st["C"] - st["S"])
            else:
                ok, why = True, "数对，顺序也达到了"
    items.append({"项": "第5问", "得": 20 if ok else 0, "满": 20, "说明": why})
    return items

if __name__ == "__main__":
    main_wrapper(QID, grade, 8192)
