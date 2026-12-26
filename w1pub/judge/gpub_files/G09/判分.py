import json
import re
import sys

题号 = "G09"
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


# 静默不会解除抑制，因而额外的单只能从第三列删字。第二列仍用来判断恢复。
检查 = {
    "X": [(2, "AC", "C"), (6, "ACE", ""), (10, "ACEG", "G"), (14, "EG", "EG"),
          (18, "ACEG", "G"), (22, "AC", "AC"), (26, "", "")],
    "Y": [(3, "BF", "F"), (7, "BDFH", "F"), (11, "BDFH", "F"), (15, "BFH", "BFH"),
          (19, "BDFH", "DF"), (23, "B", "B"), (27, "", "")]
}
范围 = {"W": "ABEF", "Z": "CDGH", "S": "AD", "L": "BCEH", "N": "FG"}


def 送达(组, 单=None):
    消息 = []
    待恢复 = ""
    for t, 活, 资格 in 检查[组]:
        遮 = ""
        if 单 is not None:
            站, i, 类, j = 单
            if i <= t < i + 7:
                遮 += 范围[站]
            if j <= t < j + 9:
                遮 += 范围[类]
        报 = "".join(c for c in 资格 if c not in 遮)
        解 = "".join(c for c in 待恢复 if c not in 活)
        if not 解:
            if not 报:
                continue
            if 消息 and 消息[-1][1] == 报 and t - 消息[-1][0] < 8:
                continue
        消息.append([t, 报, 解])
        待恢复 = "".join(c for c in 活 if c in 待恢复 or c in 报)
    return 消息


def 验收(组, 单, 分钟, 恢复):
    单据 = 送达(组, 单)
    return ([r[0] for r in 单据] == 分钟 and sum(len(r[1]) for r in 单据) == 4
            and sum(len(r[2]) for r in 单据) == 恢复)


def 编号串(x):
    return type(x) is str and re.fullmatch(r"[A-H]{0,8}", x) is not None


def 第1问(a):
    格式(type(a) is list and len(a) == 2 and all(map(编号串, a)), "第1问要写两个编号串。")
    return a == ["BCEFGH", "ABCEGH"], "至少一个时点的现场编号不对。"


def 第2问(b):
    格式(type(b) is list and len(b) == 3 and all(map(编号串, b)), "第2问要写三个编号串。")
    return b == ["AD", "BCEH", "F"], "静默、抑制或有资格进栏的编号不符。"


def 单据格式(表, i):
    格式(type(表) is list and len(表) <= 7 and all(
        type(r) is list and len(r) == 3 and 整数(r[0], 0, 27)
        and 编号串(r[1]) and 编号串(r[2]) for r in 表), f"第{i}问的条数、分钟或编号串超出提交范围。")


def 第3问(c):
    单据格式(c, 3)
    return c == 送达("X"), "X 组手机收到的时刻或两栏内容与答卷不符。"


def 第4问(d):
    单据格式(d, 4)
    return d == 送达("Y"), "Y 组手机收到的时刻或两栏内容与答卷不符。"


def 第5问(e):
    格式(type(e) is list and len(e) == 4 and e[0] in ("W", "Z") and 整数(e[1], 0, 20)
       and e[2] in ("S", "L", "N") and 整数(e[3], 0, 18), "第5问的静默单标签或起点不在范围内。")
    return (验收("X", e, [2, 14, 22, 26], 4) and 验收("Y", e, [15, 19, 23, 27], 2),
            "演练后的收信时间或两栏总字数没有全部对上。")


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
