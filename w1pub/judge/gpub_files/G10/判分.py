import json
import re
import sys
from itertools import product

题号 = "G10"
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


甲 = ["/p/24/24/42", "/r/24/42/42", "/p/22/22/22", "/z/12/12/21", "/r/31/13/31",
     "/p/44/44/44", "/r/11/11/11", "/r/41/14/41", "/p/32/32/32", "/p/42/42/24"]
乙 = ["/h/21/23/13", "/v/21/23/13", "/v/24/34/23", "/h/34/31/14",
     "/x/12/34/32", "/x/12/31/32", "/x/42/14/44", "/x/24/42/22",
     "/x/24/42/44", "/x/24/41/21", "/h/41/44/14", "/v/33/33/33"]


def 装入(式, 号, 长):
    由 = f"第{号}问"
    格式(type(式) is str and 1 <= len(式) <= 长, 由 + "应为长度在入口限制内的非空字符串。")
    格式(式.count("|") <= 8 and 式.count("(") <= 32, 由 + "的备选或分组太多。")
    # 整条都经过语法检查后才交给 re，避免由重复量词触发无界回溯。
    i = 深度 = 0
    while i < len(式):
        c = 式[i]
        if c == "(":
            深度 += 1
            格式(深度 <= 8, 由 + "的分组嵌套超过 8 层。")
            i += 3 if 式[i:i+3] in ("(?:", "(?=", "(?!") else 1
        elif c == ")":
            深度 -= 1
            格式(深度 >= 0, 由 + "的括号不成对。")
            i += 1
        elif c == "[":
            m = re.match(r"\[(?:1-4|\^?[/phvrxz1234]+)\]", 式[i:])
            格式(m is not None, 由 + "使用了未开放的方括号写法。")
            i += m.end()
        elif c == "\\":
            格式(i+1 < len(式) and 式[i+1] in "123456789" and
               (i+2 == len(式) or 式[i+2] not in "0123456789"), 由 + "的组引用不合要求。")
            i += 2
        else:
            格式(c in "/phvrxz1234.|", 由 + "含有不在入口语法内的字符。")
            i += 1
    格式(深度 == 0, 由 + "的括号不成对。")
    try:
        模式 = re.compile(式)
    except re.error:
        raise 格式错(由 + "表达式无法编译。") from None
    格式(模式.groups <= 9, 由 + "的捕获组超过九个。")
    return 模式.fullmatch


def 符合(m, a, b, c, d, e, f):
    if (a == b == "4") or (c == d == "4"):
        return False
    if m == "p":
        return a == c == f and b == d == e
    if m == "r":
        return a == d == e and b == c == f and a != b
    if m == "h":
        return a == c and b != d and e == b and f == d
    if m == "v":
        return b == d and a != c and e == a and f == c
    if m != "x" or a == c or b == d:
        return False
    return (e+f in (a+d, c+b)) and (e == f or (a != d and c != b))


def 试件(组, 类别):
    return "".join(k for k, s in zip("ABCDEFGHIJKL", 组)
                   if s[1] in 类别 and 符合(*s.replace("/", "")))


def 第1问(a):
    格式(type(a) is str and re.fullmatch("[A-J]{0,10}", a), "第1问要写甲组的编号串。")
    return a == 试件(甲, "pr"), "甲组有放错、漏放或编号顺序错误的试件。"


def 第2问(b):
    格式(type(b) is str and re.fullmatch("[A-L]{0,12}", b), "第2问要写乙组的编号串。")
    return b == 试件(乙, "prhvx"), "乙组有放错、漏放或编号顺序错误的试件。"


def 全测(测, 放行):
    for m in "phvrxz":
        for 各位 in product("1234", repeat=6):
            x, y, z, w, u, v = 各位
            p = f"/{m}/{x}{y}/{z}{w}/{u}{v}"
            要放 = 符合(m, *各位) and m in 放行
            if bool(测(p)) != 要放:
                return False, "这条正则漏掉了应放行的路径。" if 要放 else "这条正则放过了应拦下的路径。"
    return True, ""


def 第3问(c):
    return 全测(装入(c, 3, 110), "pr")


def 第4问(d):
    return 全测(装入(d, 4, 140), "hv")


def 第5问(e):
    return 全测(装入(e, 5, 260), "prhvx")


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
