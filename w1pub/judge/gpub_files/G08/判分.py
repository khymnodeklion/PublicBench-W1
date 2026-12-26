import json
import re
import sys

题号 = "G08"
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


全序 = "ABCDcimnjldhkagbEFGefHIJKLMNO"
收条 = {11: ("E", "ab"), 13: ("HIJ", "ef"), 15: ("EFG", "cd"), 21: ("bF", "g"),
      23: ("HI", "h"), 24: ("dab", "ij"), 26: ("efK", "k"), 27: ("gef", "l"), 31: ("jhJ", "mn")}
字典 = dict(zip("ABCDEFGHIJKLMNOabcdefghijklmnpqrs",
              "石桥边的旧书店又慢慢亮起了灯。小小书摊渐渐茶正铺里点也已经昨夜重新"))


def 可见(收齐, 撤回=(), 序=全序, 补划=""):
    隐 = set(补划)
    for n, (删, 加) in 收条.items():
        隐.update(删 if n in 收齐 and n not in 撤回 else 加)
    return "".join(c for c in 序 if c not in 隐)


def 印样正确(条):
    底本 = [可见([11, 13, 15, 21, 23, 24, 31]), 可见([11, 13, 15, 21, 23, 24, 27])]
    划掉 = ""
    for s, (k, r) in zip(底本, 条):
        if k + r > len(s):
            return False, "第5问的划线越出了落笔平板的可见底本。"
        划掉 += s[k:k+r]
    if len(划掉) != 5:
        return False, "划掉的字数合计不是五个。"
    k = 条[1][0]
    # 43 号比所有原收条大，即使左邻不显示，补字仍紧贴其保留位置。
    位置 = 全序.index(底本[1][k-1])+1 if k else 0
    排 = 全序[:位置] + "pqrs" + 全序[位置:]
    for 撤, 稿 in [((), "石桥边的书铺昨夜重新点起了灯。"),
                  ((31, 26), "石桥边的书铺里昨夜重新亮起了灯。"),
                  ((27, 31), "石桥边的书铺里昨夜重新点起了灯。")]:
        显 = 可见(收条, 撤, 排, 划掉)
        if "".join(字典[c] for c in 显) != 稿:
            return False, "至少一张印样不符。"
    return True, ""


def 串格式(行, i):
    式 = r"[A-Oa-n^][A-Oa-n]{0,28}" if i == 2 else r"[A-Oa-n]{0,29}"
    格式(type(行) is list and len(行) == (3 if i <= 2 else 2)
       and all(type(s) is str and re.fullmatch(式, s) for s in 行), f"第{i}问的串数、长度或字标不合要求。")


def 第1问(a):
    串格式(a, 1)
    return a == ["E", "HIJ", "EFG"], "底稿上被划掉的字标有误。"


def 第2问(b):
    串格式(b, 2)
    return b == ["abF", "dHI", "cdab"], "落笔时的左邻或划线对象有误。"


def 第3问(c):
    串格式(c, 3)
    return c == [可见([11, 13, 15, 21, 23, 24, 26]), 可见(收条)], "至少一份合稿的可见字标或字序不对。"


def 第4问(d):
    串格式(d, 4)
    return d == [可见(收条, (15, 23)), 可见(收条, (13, 24, 26))], "至少一份撤回稿的字标或字序不对。"


def 第5问(e):
    格式(type(e) is list and len(e) == 2 and all(
        type(p) is list and len(p) == 2 and 整数(p[0], 0, 29) and 整数(p[1], 1, 4) for p in e),
        "第5问只收两对合法的起点和划掉字数。")
    return 印样正确(e)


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
