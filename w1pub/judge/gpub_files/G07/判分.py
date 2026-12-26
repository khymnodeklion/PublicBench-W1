import json
import sys

题号 = "G07"
分值 = (10, 15, 20, 25, 30)


class 拒收(Exception):
    """整份答卷读不了：不是 JSON、不是对象、太大、键重复、一问都没有。"""


class 格式错(Exception):
    """某一问没按提交说明写：只零这一问，其余照判。"""


def 要求(条件, 原因):
    if not 条件:
        raise 拒收(原因)


def 格式(条件, 原因):
    if not 条件:
        raise 格式错(原因)


def 不重键(各对):
    结果 = {}
    for 键, 值 in 各对:
        要求(键 not in 结果, "同一对象里有重复的键。")
        结果[键] = 值
    return 结果


def 非数(_):
    raise 拒收("数字不能写成 NaN 或无穷大。")


def 收卷(原文):
    要求(len(原文) <= 3000, "文件超过 3000 字节。")
    if 原文.startswith(b"\xef\xbb\xbf"):
        原文 = 原文[3:]
    try:
        卷 = json.loads(原文.decode("utf-8"), object_pairs_hook=不重键, parse_constant=非数)
    except (ValueError, RecursionError):
        raise 拒收("文件不是有效的 UTF-8 JSON，或嵌套过深。") from None
    要求(type(卷) is dict, "最外层必须是一个 JSON 对象。")
    要求(any(k in 卷 for k in "12345"), "答卷里一问也没有，键名要用 \"1\" 到 \"5\"。")
    return 卷


def 整数(值, 下, 上):
    return type(值) is int and 下 <= 值 <= 上


def 列(x, 上限, 下, 上):
    return type(x) is list and len(x) <= 上限 and all(整数(n, 下, 上) for n in x)


def 名单(表, 版):
    结果 = []
    for f in (1, 2, 3):
        原 = [(i, x, v, a) for i, (p, x, v, a) in enumerate(表, 1) if p == f]
        启用 = [r for r in 原 if r[3] == 1 or (版 == "庚" and r[3] is None)]

        def 冻结(r):
            if f == 1:
                return 版 == "辛" or (r[1] is None and 版 != "乙")
            return f == 2 and r[1] == 0

        def 等级(r):
            if r[2] is None:
                return 0 if 版 == "戊" else -1
            return r[2]

        入围 = [r for r in 启用 if 版 == "己" or not 冻结(r)]
        if 版 == "丙":
            入围 = [r for r in 入围 if r[2] is not None]
        最高 = max(map(等级, 入围), default=-2)
        胜 = [r[0] for r in 入围 if 等级(r) == 最高 and not 冻结(r)]
        if 版 == "丁":
            胜 = 胜[:1]
        if not 胜 and 原 and 版 == "甲":
            continue
        结果.extend((f, t) for t in (胜 or [None]))
    return 结果


def 合格回归(表):
    正 = 名单(表, "六")
    return all(名单(表, 版) != 正 for 版 in "甲乙丙丁戊己庚辛")


def 第1问(a):
    格式(type(a) is list and len(a) == 2 and all(列(x, 8, 11, 18) for x in a), "第1问要写两列有效片号。")
    return a == [[12, 17], [11, 13, 14, 15, 16, 18]], "停映和保留的片号或顺序不对。"


def 第2问(b):
    格式(列(b, 16, 101, 116), "第2问应为不超过 16 项的轨号数组。")
    return b == [101, 104, 109, 112, 114, 116], "冻结登记对应的轨号或顺序不对。"


def 第3问(c):
    格式(type(c) is list and len(c) <= 24 and all(
        type(r) is list and len(r) == 2 and 整数(r[0], 11, 18) and
        (r[1] is None or 整数(r[1], 101, 116)) for r in c), "第3问的行数、片号或轨号不合要求。")
    return (c == [[11, 102], [11, 103], [13, 106], [13, 107], [14, None], [15, 110], [16, 113], [18, None]],
            "试迁名单的行、次数或顺序与第六版不符。")


def 第4问(d):
    格式(列(d, 6, 1, 4) and len(d) == 6, "第4问只收六个 1 至 4 的整数。")
    return (d[0] in (2, 3) and d[1:4] == [4, 2, 3] and d[4] in (3, 4) and d[5] == 3), "这组片段在允许的库上会交出错误名单。"


def 第5问(e):
    格式(type(e) is list and len(e) == 6 and all(
        type(r) is list and len(r) == 4 and 整数(r[0], 1, 3) and
        all(v is None or 整数(v, 0, 2) for v in r[1:3]) and
        (r[3] is None or 整数(r[3], 0, 1)) for r in e), "第5问需六条轨，每条四个字段都要在取值范围内。")
    return 合格回归(e), "至少有一种旧改法在这六条轨上给出了和第六版相同的名单。"


各问 = (第1问, 第2问, 第3问, 第4问, 第5问)


def 判卷(原文):
    卷 = 收卷(原文)
    明细 = []
    for i, (检查, 满) in enumerate(zip(各问, 分值), 1):
        键 = str(i)
        if 键 not in 卷:
            对, 类别, 说明 = False, "没答", f"没答：答卷里没有键 \"{键}\"。"
        elif 卷[键] is None:
            对, 类别, 说明 = False, "没答", f"没答：键 \"{键}\" 写的是 null。"
        else:
            try:
                对, 错因 = 检查(卷[键])
            except 格式错 as e:
                对, 类别, 说明 = False, "格式不对", f"格式不对（没按提交说明写）：{e}"
            else:
                if type(对) is not bool:
                    raise RuntimeError("判分条目有误")
                类别, 说明 = ("对", "这一问答对了。") if 对 else ("答错", "答错：" + 错因)
        明细.append({"项": f"第{i}问", "得": 满 if 对 else 0, "满": 满, "类别": 类别, "说明": 说明})
    报告 = {"题号": 题号, "状态": "已判", "得分": sum(x["得"] for x in 明细), "满分": 100, "明细": 明细}
    多 = [k for k in 卷 if k not in ("1", "2", "3", "4", "5")]
    if 多:
        报告["提醒"] = ["答卷里有不认识的键：" + "、".join(多)[:200] + "。这些键没有判，也不扣分。"]
    return 报告


def 主程序():
    try:
        if len(sys.argv) != 2:
            raise RuntimeError("缺少答卷路径")
        with open(sys.argv[1], "rb") as 文件:
            报告 = 判卷(文件.read(3001))
        码 = 0
    except 拒收 as e:
        码, 报告 = 1, {"题号": 题号, "状态": "拒收", "得分": 0, "满分": 100,
                     "说明": f"整份拒收（答卷整体读不了，没按提交说明写）：{e}"}
    except Exception as e:
        码, 报告 = 2, {"题号": 题号, "状态": "判卷故障", "说明": f"判卷故障（{type(e).__name__}）。"}
    sys.stdout.buffer.write((json.dumps(报告, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    return 码


if __name__ == "__main__":
    sys.exit(主程序())
