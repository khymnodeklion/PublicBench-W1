"""中档「动态网格寻路工具（做网页）」。和考场一样：先核文件包格式，再在断网浏览器里操作页面，
按每个用例的标准快照逐步比对。标准快照在出包时算好存进答案文件。"""
import json
from pathlib import Path

from . import _box as isolation
from . import as_json
from .pf_submit import InputError, submission
from .pf_tasks import _integer, _strict_equal

UI = {
    "wall": (4, "点击普通格可以加墙，再点一次可以拆墙。"),
    "start": (3, "通过界面能把起点移到指定空格。"),
    "goal": (3, "通过界面能把终点移到指定空格。"),
    "invalid": (3, "把端点移入墙时，地图保持原样并出现错误提示。"),
    "reset": (3, "编辑后点击恢复，地图和显示的路径都回到初始状态。"),
    "blocked": (4, "通过界面封住起点后显示不可达，拆墙后恢复正确距离。"),
    "markers": (3, "在地图上能分辨起点、终点、障碍和可走格。"),
    "path": (4, "地图标出的路线连续、避开障碍，步数等于四邻接最短距离。"),
    "distance": (3, "界面显示的距离与地图吻合，移动端点后也会更新。"),
}


def observe(files, cases):
    source = (Path(__file__).resolve().parent / "drivers" / "pathfinding" / "pathfinding.cjs").read_text("utf-8")
    result = isolation.run(isolation.BROWSER, ["node", "-e", source],
                           isolation.encode({"files": files, "cases": cases}), timeout=150)
    if result.returncode:
        raise isolation.IsolationError("寻路验收环境未完成运行：" + result.stderr[-400:].decode(errors="replace"))
    return json.loads(result.stdout)


def check_case(expected, actual):
    if not isinstance(actual, dict) or set(actual) != {"snapshots"} or not isinstance(actual["snapshots"], list):
        return False, "缺少规范 snapshots 观测。"
    rows = actual["snapshots"]
    if len(rows) != len(expected["snapshots"]):
        return False, "动作与状态快照数量不一致。"
    for index, (row, want) in enumerate(zip(rows, expected["snapshots"])):
        if not isinstance(row, dict):
            return False, f"第 {index+1} 步状态不是对象。"
        if not _strict_equal({k: v for k, v in row.items() if k != "path"}, want):
            return False, f"第 {index+1} 步地图、距离或错误状态不符。"
        if "path" not in row:
            return False, f"第 {index+1} 步缺少 path。"
        path = row["path"]
        if want["distance"] is None:
            if path is not None:
                return False, f"第 {index+1} 步不可达却保留了路线。"
            continue
        if not isinstance(path, list) or len(path) != want["distance"]+1:
            return False, f"第 {index+1} 步路线长度不是最短距离。"
        for cell in path:
            if not isinstance(cell, list) or len(cell) != 2 or not _integer(cell[0], 0, want["width"]-1) or not _integer(cell[1], 0, want["height"]-1) or cell in want["walls"]:
                return False, f"第 {index+1} 步路线包含非法坐标或穿墙。"
        if path[0] != want["start"] or path[-1] != want["goal"] or any(abs(a[0]-b[0])+abs(a[1]-b[1]) != 1 for a, b in zip(path, path[1:])):
            return False, f"第 {index+1} 步路线端点或四邻接规则不符。"
    return True, "全部动作观测满足本用例要求。"


def verdict(files, cfg):
    complete = all(isinstance(files.get(k), str) and files[k].strip() for k in cfg["required"])
    cases = [{"id": c["id"], "input": c["input"]} for c in cfg["cases"]] if complete else []
    receipt = observe(files, cases) if files.get("index.html", "").strip() else {
        "checks": {key: False for key in UI}, "observations": {}}
    checks = receipt["checks"]
    if set(checks) != set(UI) or any(type(value) is not bool for value in checks.values()):
        raise ValueError("浏览器未交回完整的逐条结果")
    details = [{"id": "deliverables", "label": "四份必需文件齐全且非空。", "max": 10, "score": 10 * complete}]
    if complete:
        for case in cfg["cases"]:
            passed, reason = check_case(case["expected"], receipt["observations"][case["id"]])
            details.append({"id": case["id"], "label": case["purpose"], "max": case["points"],
                            "score": case["points"] if passed else 0, "why": reason})
    else:
        details.extend({"id": c["id"], "label": c["purpose"], "max": c["points"], "score": 0,
                        "why": "必需交付文件缺失。"} for c in cfg["cases"])
    details = [*details, *({"id": key, "label": label, "score": weight * checks[key], "max": weight,
                            "why": "操作通过。" if checks[key] else "页面没有呈现要求的结果。"}
                           for key, (weight, label) in UI.items())]
    return {"score": sum(d["score"] for d in details), "maximum": 100, "details": details}


def judge(clean, answers, cfg):
    bundle = as_json(clean)
    files = bundle.get("files")
    ok = isinstance(files, dict)
    if ok:
        try:
            submission(bundle)
        except InputError:
            ok = False
    if not ok:
        return dict(score=0, reason="项目文件格式待核", failure="format")
    return verdict(files, cfg)
