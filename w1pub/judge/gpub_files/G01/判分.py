# G01 依赖版本解析 判分程序。只用 Python 标准库。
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
# ---- G01 判分 ----
QID = "G01"
import os
TRUTH = {"第1问": {"A": ["0.4.2"], "B": [], "C": ["0.6.4", "0.5.4", "0.5.2"], "D": ["3.1.1"]}, "第2问": {"已定": {"log-sink": "1.4.3", "form-guard": "0.4.2", "date-fmt": "2.2.2", "json-lite": "0.3.2"}, "卡在": "color-term"}, "第3问": {"log-sink": "1.4.3", "form-guard": "0.4.2", "date-fmt": "2.1.0", "json-lite": "0.3.2", "color-term": "0.5.2", "http-kit": "1.4.2", "auth-mw": "3.1.1", "retry-it": "1.2.0"}, "第4问": {"log-sink": "1.4.3", "form-guard": "0.4.2", "date-fmt": "2.1.0", "json-lite": "0.3.2", "color-term": "0.5.4", "auth-mw": "3.1.1", "http-kit": "3.2.2"}, "第5问": {"^0.5.0": "失败", "^0.6.0": {"log-sink": "1.4.3", "form-guard": "0.6.3", "date-fmt": "2.1.0", "json-lite": "0.3.2", "http-kit": "1.4.2", "color-term": "0.5.2", "auth-mw": "3.1.1", "retry-it": "1.2.0"}}}

def as_map(x):
    """结果表：字符串「失败」或者 {包名: 版本字符串}。格式不对返回 (None, 原因)。"""
    if x == "失败":
        return "失败", ""
    if not isinstance(x, dict) or not x:
        return None, "要写成「包名 → 版本」的对象，或者字符串「失败」"
    for k, v in x.items():
        if not isinstance(v, str):
            return None, "包 %s 的版本要写成字符串" % k
    return x, ""

def diff_maps(got, truth):
    if got == truth:
        return ""
    if got == "失败" and truth != "失败":
        return "其实能解析成功"
    if truth == "失败":
        return "其实会解析失败"
    miss = [k for k in truth if k not in got]
    extra = [k for k in got if k not in truth]
    wrong = [k for k in truth if k in got and got[k] != truth[k]]
    parts = []
    if miss: parts.append("少了 " + "、".join(miss))
    if extra: parts.append("多了 " + "、".join(extra))
    if wrong: parts.append("版本不对：" + "、".join(wrong))
    return "；".join(parts)

def grade(ans):
    need_keys(ans, ["第1问", "第2问", "第3问", "第4问", "第5问"])
    items = []
    # 第 1 问
    a = ans["第1问"]; ok = False
    if not isinstance(a, dict) or set(a.keys()) != {"A", "B", "C", "D"}:
        why = Fmt("第 1 问要写成对象，键正好是 A、B、C、D")
    elif not all(isinstance(a[k], list) and all(isinstance(v, str) for v in a[k]) for k in "ABCD"):
        why = Fmt("第 1 问每个字母要写成版本字符串的数组")
    else:
        bad = [k for k in "ABCD" if sorted(a[k]) != sorted(TRUTH["第1问"][k]) or len(set(a[k])) != len(a[k])]
        ok = not bad
        why = "四个都对" if ok else "这几个不对：" + "、".join(bad)
    items.append({"项": "第1问", "得": 15 if ok else 0, "满": 15, "说明": why})
    # 第 2 问
    a = ans["第2问"]; ok = False
    if not isinstance(a, dict) or set(a.keys()) != {"已定", "卡在"}:
        why = Fmt("第 2 问要写成对象，键正好是 已定、卡在")
    else:
        m, w = as_map(a["已定"])
        if m is None or m == "失败":
            why = Fmt("「已定」" + (w or "要写成包名 → 版本的对象"))
        elif not isinstance(a["卡在"], str):
            why = Fmt("「卡在」要写包名字符串")
        else:
            d = diff_maps(m, TRUTH["第2问"]["已定"])
            ok = (not d) and a["卡在"] == TRUTH["第2问"]["卡在"]
            why = "对" if ok else "；".join(x for x in [("已定的包：" + d) if d else "", "卡住的包不对" if a["卡在"] != TRUTH["第2问"]["卡在"] else ""] if x)
    items.append({"项": "第2问", "得": 15 if ok else 0, "满": 15, "说明": why})
    # 第 3、4 问
    for q, full in (("第3问", 30), ("第4问", 20)):
        m, w = as_map(ans[q])
        if m is None:
            ok, why = False, Fmt(w)
        else:
            d = diff_maps(m, TRUTH[q]); ok = not d; why = "对" if ok else d
        items.append({"项": q, "得": full if ok else 0, "满": full, "说明": why})
    # 第 5 问
    a = ans["第5问"]; ok = False
    if not isinstance(a, dict) or set(a.keys()) != {"^0.5.0", "^0.6.0"}:
        why = Fmt("第 5 问要写成对象，键正好是 ^0.5.0、^0.6.0")
    else:
        ws = []; fmt = False
        for k in ("^0.5.0", "^0.6.0"):
            m, w = as_map(a[k])
            if m is None:
                ws.append(k + "：" + w); fmt = True
            else:
                d = diff_maps(m, TRUTH["第5问"][k])
                if d: ws.append(k + "：" + d)
        ok = not ws
        why = "两种改法都对" if ok else ((Fmt if fmt else str)("；".join(ws)))
    items.append({"项": "第5问", "得": 20 if ok else 0, "满": 20, "说明": why})
    return items

if __name__ == "__main__":
    main_wrapper(QID, grade, 8192)
