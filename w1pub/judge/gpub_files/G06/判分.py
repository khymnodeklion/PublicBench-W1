import json
import re
import sys

题号 = "G06"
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


def 时分(s):
    return type(s) is str and re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9]", s) is not None


def 试投(参数):
    b = 参数[0]
    表 = [int(s[:2])*60 + int(s[2:]) for s in 参数[1:]]
    if any(not 12 <= v-u <= 28 for u, v in zip(表, 表[1:])) or 表[1] % 5 or 表[3] % 4:
        return False
    春, 秋 = [], []
    for x, d in zip(表, (2, 0, 15, -2, 27)):
        t = x - b - d
        春.append(t + (210 if x < 150 else 180))
        if x < 150:
            秋.append(t + 180)
        if x >= 120:
            秋.append(t + 210)
    return (sorted(春) == [300, 316, 316, 319, 319] and
            sorted(秋) == [270, 286, 289, 316, 319, 346, 349])


def 第1问(a):
    格式(type(a) is list and len(a) == 4 and all(map(时分, a)), "第1问要写四个合法的时分。")
    return a == ["0159", "0231", "0218", "0218"], "有挂钟读数与该分钟的偏移不符。"


def 第2问(b):
    格式(type(b) is list and len(b) == 3 and
       all(type(x) is list and len(x) <= 2 and all(map(时分, x)) for x in b), "第2问的时刻清单格式不对。")
    return b == [["0535"], ["0516", "0546"], ["0535"]], "有原定期号漏写、多写或时刻不对。"


def 提醒格式(表, i):
    格式(type(表) is list and len(表) <= 16 and
       all(type(s) is str and len(s) == 5 and 时分(s[:4]) and s[4] in "ABCDEFGH" for s in 表),
       f"第{i}问最多收 16 个时分加版名。")


def 第3问(c):
    提醒格式(c, 3)
    return c == ["0500A", "0514F", "0520E", "0524C", "0534D", "0539H"], "春季的提醒版名、时刻或排列与回执不符。"


def 第4问(d):
    提醒格式(d, 4)
    return (d == ["0430A", "0446B", "0447C", "0514D", "0520E", "0524C", "0550F", "0600H", "0609G"],
            "秋季的提醒版名、时刻或排列与回执不符。")


def 第5问(e):
    格式(type(e) is list and len(e) == 6 and 整数(e[0], 10, 30) and
       all(时分(s) and "0130" <= s <= "0320" for s in e[1:]), "第5问的参数格式或取值范围不对。")
    return 试投(e), "参数没通过印台与间距要求，或试投后两天的回执没有全部对上。"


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
