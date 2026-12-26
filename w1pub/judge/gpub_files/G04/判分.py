# G04 混淆矩阵丢了 判分程序。只用 Python 标准库。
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
# ---- G04 判分 ----
QID = "G04"
TRUTH = {"第1问": {"总数": 633, "判对": 532}, "第2问": {"账单": 121, "物流": 127, "退货": 120, "技术": 164}, "第3问": {"账单": 138, "物流": 158, "退货": 163, "技术": 174}, "第4问": {"优先队列": ["账单", "退货"], "互相错分": 16}, "第5问": {"账单": {"账单": 121, "物流": 3, "退货": 13, "技术": 8}, "物流": {"账单": 2, "物流": 127, "退货": 23, "技术": 0}, "退货": {"账单": 3, "物流": 24, "退货": 120, "技术": 2}, "技术": {"账单": 12, "物流": 4, "退货": 7, "技术": 164}}}
CLS = ["账单", "物流", "退货", "技术"]

def _ints(a, keys):
    if not isinstance(a, dict) or set(a.keys()) != set(keys):
        return Fmt("要写成对象，键正好是 " + "、".join(keys))
    for k in keys:
        if not is_int(a[k]):
            return Fmt("「%s」要写整数" % k)
    return ""

def grade(ans):
    need_keys(ans, ["第1问", "第2问", "第3问", "第4问", "第5问"])
    items = []
    # 第 1 问
    w = _ints(ans["第1问"], ["总数", "判对"])
    if w:
        ok, why = False, w
    else:
        bad = [k for k in ("总数", "判对") if ans["第1问"][k] != TRUTH["第1问"][k]]
        ok = not bad; why = "对" if ok else "不对：" + "、".join(bad)
    items.append({"项": "第1问", "得": 15 if ok else 0, "满": 15, "说明": why})
    # 第 2、3 问
    for q, pts, what in (("第2问", 20, "判对条数"), ("第3问", 20, "判成该类的条数")):
        w = _ints(ans[q], CLS)
        if w:
            ok, why = False, w
        else:
            bad = [k for k in CLS if ans[q][k] != TRUTH[q][k]]
            ok = not bad; why = "对" if ok else "这几类的%s不对：%s" % (what, "、".join(bad))
        items.append({"项": q, "得": pts if ok else 0, "满": pts, "说明": why})
    # 第 4 问
    a = ans["第4问"]
    if not isinstance(a, dict) or set(a.keys()) != {"优先队列", "互相错分"}:
        ok, why = False, Fmt("要写成对象，键正好是 优先队列、互相错分")
    elif not isinstance(a["优先队列"], list) or len(a["优先队列"]) != 2 or any(x not in CLS for x in a["优先队列"]) \
            or a["优先队列"][0] == a["优先队列"][1]:
        ok, why = False, Fmt("「优先队列」要写两个不同的类别名")
    elif not is_int(a["互相错分"]):
        ok, why = False, Fmt("「互相错分」要写整数")
    else:
        g_ok = sorted(a["优先队列"]) == sorted(TRUTH["第4问"]["优先队列"])
        n_ok = a["互相错分"] == TRUTH["第4问"]["互相错分"]
        ok = g_ok and n_ok
        why = "对" if ok else "；".join(x for x, b in (("优先队列不对", not g_ok), ("互相错分的条数不对", not n_ok)) if b)
    items.append({"项": "第4问", "得": 20 if ok else 0, "满": 20, "说明": why})
    # 第 5 问
    a = ans["第5问"]
    if not isinstance(a, dict) or set(a.keys()) != set(CLS):
        ok, why = False, Fmt("要写成对象，外层键正好是四个实际类别")
    else:
        w = ""
        for r in CLS:
            w = _ints(a[r], CLS)
            if w:
                w = Fmt("「%s」这一行：%s" % (r, w)); break
        if w:
            ok, why = False, w
        else:
            bad = ["%s→%s" % (r, c) for r in CLS for c in CLS if a[r][c] != TRUTH["第5问"][r][c]]
            ok = not bad
            why = "对" if ok else "有 %d 个格子不对" % len(bad)
    items.append({"项": "第5问", "得": 25 if ok else 0, "满": 25, "说明": why})
    return items

if __name__ == "__main__":
    main_wrapper(QID, grade, 4096)
