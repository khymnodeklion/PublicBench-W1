# G05 误删之后 判分程序。只用 Python 标准库。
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
# ---- G05 判分 ----
QID = "G05"
TRUTH = {'第1问': ['B01', 'B04', 'B06', 'B07'], '第2问': ['B03', 'B08', 'B09', 'B10', 'B11', 'B12', 'B13', 'B14', 'B16'], '第3问': 95174, '第4问': ['B01', 'B02', 'B03', 'B04', 'B06', 'B07', 'L1206a', 'L1206b', 'L1207a', 'L1207b', 'L1208a', 'L1208b', 'L1209a', 'L1209b', 'L1210a', 'L1210b', 'L1211a', 'L1211b', 'L1212a', 'L1212b', 'L1213a', 'L1213b', 'L1214a'], '第5问': ['B01', 'B04', 'B06', 'L1211a', 'L1211b', 'L1212a', 'L1212b', 'L1213a', 'L1213b', 'L1214a', 'L1214b', 'L1215a', 'L1215b', 'L1216a', 'L1216b', 'L1217a', 'L1217b', 'L1218a', 'L1218b', 'L1219a', 'L1219b']}
DATA = {'T': 93991, 'bad': ['B03', 'B08'], 'missing': ['L1220a'], 'backups': {'B01': {'type': '全量', 'base': None, 'end': 50015, 'size10': 1200}, 'B02': {'type': '增量', 'base': 'B01', 'end': 53193, 'size10': 19}, 'B03': {'type': '增量', 'base': 'B02', 'end': 56551, 'size10': 21}, 'B04': {'type': '差异', 'base': 'B01', 'end': 59649, 'size10': 66}, 'B06': {'type': '增量', 'base': 'B04', 'end': 66245, 'size10': 41}, 'B07': {'type': '增量', 'base': 'B06', 'end': 69441, 'size10': 34}, 'B08': {'type': '全量', 'base': None, 'end': 72594, 'size10': 1215}, 'B09': {'type': '增量', 'base': 'B08', 'end': 75815, 'size10': 20}, 'B10': {'type': '增量', 'base': 'B09', 'end': 79002, 'size10': 21}, 'B11': {'type': '差异', 'base': 'B08', 'end': 82191, 'size10': 70}, 'B12': {'type': '增量', 'base': 'B11', 'end': 85493, 'size10': 22}, 'B13': {'type': '增量', 'base': 'B12', 'end': 88761, 'size10': 20}, 'B14': {'type': '增量', 'base': 'B13', 'end': 91912, 'size10': 23}, 'B16': {'type': '增量', 'base': 'B14', 'end': 98573, 'size10': 44}}, 'no_file': ['B05', 'B15'], 'logs': {'L1206a': [49870, 51492, 12], 'L1206b': [51492, 53070, 12], 'L1207a': [53070, 54711, 13], 'L1207b': [54711, 56417, 13], 'L1208a': [56417, 57969, 12], 'L1208b': [57969, 59527, 12], 'L1209a': [59527, 61204, 12], 'L1209b': [61204, 62768, 12], 'L1210a': [62768, 64401, 13], 'L1210b': [64401, 66090, 13], 'L1211a': [66090, 67644, 11], 'L1211b': [67644, 69313, 12], 'L1212a': [69313, 70907, 11], 'L1212b': [70907, 72456, 12], 'L1213a': [72456, 74018, 12], 'L1213b': [74018, 75669, 11], 'L1214a': [75669, 77316, 13], 'L1214b': [77316, 78873, 13], 'L1215a': [78873, 80474, 12], 'L1215b': [80474, 82037, 12], 'L1216a': [82037, 83718, 12], 'L1216b': [83718, 85366, 11], 'L1217a': [85366, 86921, 12], 'L1217b': [86921, 88605, 12], 'L1218a': [88605, 90176, 11], 'L1218b': [90176, 91773, 11], 'L1219a': [91773, 93474, 12], 'L1219b': [93474, 95174, 13], 'L1220a': [95174, 96863, 13], 'L1220b': [96863, 98418, 12], 'L1221a': [98418, 100105, 13]}, 'best10': 1520}   # 第 5 问按手册规则模拟用

def _id_list(a, ordered, allowed):
    if not isinstance(a, list) or any(not isinstance(x, str) for x in a):
        return Fmt("要写成字符串数组")
    if any(x not in allowed for x in a):
        return Fmt("有不认识的编号：" + "、".join(x for x in a if x not in allowed)[:200])
    if not ordered and len(set(a)) != len(a):
        return Fmt("有重复的编号")
    return ""

def _simulate(seq):
    """按手册第 5、6 条检查恢复顺序，返回 (能不能用, 原因, 总大小×10)"""
    B = DATA["backups"]; L = DATA["logs"]; T = DATA["T"]
    bad = set(DATA["bad"]); missing = set(DATA["missing"])
    if not seq:
        return False, "一个文件也没写", 0
    state = None; prev = None; in_logs = False; cost = 0
    for k, f in enumerate(seq):
        if f in B:
            b = B[f]
            if f in bad:
                return False, "%s 校验失败，不能用" % f, 0
            if in_logs:
                return False, "开始重放日志以后不能再恢复备份（%s）" % f, 0
            if k == 0:
                if b["type"] != "全量":
                    return False, "第一个要是全量", 0
            else:
                if b["type"] == "全量":
                    return False, "全量只能放在第一个（%s）" % f, 0
                if b["base"] != prev:
                    return False, "%s 的基准不是紧挨着的上一个备份" % f, 0
            state = b["end"]; prev = f; cost += b["size10"]
        elif f in L:
            a, z, sz = L[f]
            if f in missing or f in bad:
                return False, "%s 不能用" % f, 0
            if state is None:
                return False, "日志前面要先恢复备份", 0
            if not (a <= state < z):
                return False, "%s 接不上（当时数据库在 LSN %d）" % (f, state), 0
            in_logs = True
            if k == len(seq) - 1:
                if not (state <= T <= z):
                    return False, "最后一份日志里到不了目标 LSN", 0
                state = T
            else:
                state = z
            cost += sz
        else:
            return False, "不认识 %s" % f, 0
    if state != T:
        return False, "最后停不到目标 LSN %d" % T, 0
    return True, "", cost

def grade(ans):
    need_keys(ans, ["第1问", "第2问", "第3问", "第4问", "第5问"])
    allb = list(DATA["backups"].keys()) + DATA["no_file"]
    allf = allb + list(DATA["logs"].keys())
    items = []
    # 第 1 问
    w = _id_list(ans["第1问"], True, allb)
    ok = (not w) and ans["第1问"] == TRUTH["第1问"]
    items.append({"项": "第1问", "得": 15 if ok else 0, "满": 15, "说明": w or ("对" if ok else "备份或顺序不对")})
    # 第 2 问
    w = _id_list(ans["第2问"], False, allb)
    ok = (not w) and sorted(ans["第2问"]) == sorted(TRUTH["第2问"])
    items.append({"项": "第2问", "得": 20 if ok else 0, "满": 20, "说明": w or ("对" if ok else "列的备份不对")})
    # 第 3 问
    a = ans["第3问"]
    if not is_int(a):
        ok, why = False, Fmt("要写一个整数")
    else:
        ok = a == TRUTH["第3问"]; why = "对" if ok else "LSN 不对"
    items.append({"项": "第3问", "得": 20 if ok else 0, "满": 20, "说明": why})
    # 第 4 问
    w = _id_list(ans["第4问"], False, allf)
    if w:
        ok, why = False, w
    else:
        got = set(ans["第4问"]); want = set(TRUTH["第4问"])
        ok = got == want
        why = "对" if ok else "多写了 %d 个，漏了 %d 个" % (len(got - want), len(want - got))
    items.append({"项": "第4问", "得": 20 if ok else 0, "满": 20, "说明": why})
    # 第 5 问
    w = _id_list(ans["第5问"], True, allf)
    if w:
        ok, why = False, w
    else:
        good, why, cost = _simulate(ans["第5问"])
        if not good:
            ok = False
        elif cost != DATA["best10"]:
            ok = False; why = "能恢复，但要取回 %.1f GB，不是最少" % (cost / 10)
        else:
            ok = True; why = "对"
    items.append({"项": "第5问", "得": 25 if ok else 0, "满": 25, "说明": why})
    return items

if __name__ == "__main__":
    main_wrapper(QID, grade, 4096)
