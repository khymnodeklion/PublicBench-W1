"""一场考试：按目录顺序逐题问模型，答卷存到「结果」文件夹，最后判分。中途停了可以接着考。
不限时，不算效率；用时和用量只记下来给人看。key 不写进任何结果文件。"""
import json
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from . import EDITION, api
from . import judge as J

ROOT = Path(__file__).resolve().parents[1]
ITEMS = ROOT / "items"
ANSWERS = ROOT / "answers"
RESULTS = ROOT / "结果"
DOCKER_FAMILIES = {"lad_edit_tests", "c_sql", "c_layout", "c_brand", "c_refactor", "c_table", "c_cart", "pathfinding"}
IMAGES = ("python:3.13.15-alpine", "modelbench-browser:1")


def catalog():
    return json.loads((ITEMS / "目录.json").read_text(encoding="utf-8"))


def models_as_of():
    try:
        return read(Path(__file__).resolve().parent / "models.json").get("as_of", "")
    except (OSError, ValueError):
        return ""


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def docker_status():
    exe = shutil.which("docker")
    if not exe:
        return dict(ok=False, text="没找到 Docker。有 8 道题（修 bug、网页、SQL）要在 Docker 里判，没有就记「未判」。")
    try:
        subprocess.run([exe, "info"], capture_output=True, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError):
        return dict(ok=False, text="Docker 没在运行。先打开 Docker Desktop，再点「重新检查」。")
    missing = [i for i in IMAGES if subprocess.run([exe, "image", "inspect", i], capture_output=True).returncode]
    if missing:
        return dict(ok=False, missing=missing, text="Docker 在，但判卷用的镜像还没准备：" + "、".join(missing) + "。点「准备判卷镜像」（要联网，几分钟）。")
    return dict(ok=True, text="Docker 和判卷镜像都在。")


def prepare_images():
    exe = shutil.which("docker")
    if not exe:
        return "没找到 Docker"
    out = []
    r = subprocess.run([exe, "pull", IMAGES[0]], capture_output=True, text=True)
    out.append(("拉取 " + IMAGES[0], r.returncode))
    with open(ROOT / "docker" / "browser.Dockerfile", "rb") as f:
        r = subprocess.run([exe, "build", "-t", IMAGES[1], "-"], stdin=f, capture_output=True, text=True)
    out.append(("构建 " + IMAGES[1], r.returncode))
    return "；".join(f"{a}{'成功' if c == 0 else '失败'}" for a, c in out)


def new_run(profile):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^\w.-]+", "_", profile["model"])[:60]
    folder = RESULTS / f"{stamp}-{safe}"
    n = 2
    while folder.exists():                  # 同一秒同一个模型开了两场，别混进一个文件夹
        folder = RESULTS / f"{stamp}-{safe}-{n}"; n += 1
    info = dict(edition=EDITION, model=profile["model"], name=profile.get("name") or profile["model"],
                endpoint=profile["base_url"], local=api.is_local(profile["base_url"]), started=datetime.now().isoformat(timespec="seconds"),
                status="考试中", price=profile.get("price"), currency=profile.get("currency"),
                max_output_tokens=profile.get("max_output_tokens"), note="不限时；只算卷面，不算效率。")
    write(folder / "考试信息.json", info)
    return folder


def runs():
    if not RESULTS.exists():
        return []
    out = []
    for f in sorted(RESULTS.iterdir(), reverse=True):
        if (f / "考试信息.json").exists():
            info = read(f / "考试信息.json")
            score = read(f / "成绩.json") if (f / "成绩.json").exists() else None
            done = len(list((f / "答卷").glob("*.json"))) if (f / "答卷").exists() else 0
            out.append(dict(id=f.name, info=info, done=done, total=len(catalog()["items"]),
                            score=score and score.get("卷面分"), review=score and score.get("人工终审")))
    return out


def has_images(item):
    parts = [item["prompt"], *item["turns"], *(h["content"] for h in item["history"])]
    return any(isinstance(p, list) and any(x.get("type") == "image" for x in p) for p in parts)


def ask_item(item, profile, key, stop, live):
    style = api.style_of(profile["base_url"])
    messages = [dict(role=h["role"], content=api.content(h["content"], style)) for h in item["history"]]
    prompts = [*item["turns"], item["prompt"]]
    answers, calls = [], []
    for prompt in prompts:
        messages.append(dict(role="user", content=api.content(prompt, style)))
        reply = None
        for attempt in range(4):
            try:
                reply = api.ask(profile["base_url"], key, profile["model"], item["system"], messages,
                                max_tokens=profile.get("max_output_tokens") if style == "anthropic" else None,
                                on_text=live, stop=stop)
                break
            except api.ApiError as e:
                if e.status == 400 and has_images(item):
                    # 只认文字的模型收到图片会报 400：这题记 0 分往下考，别让整场停在这里
                    return answers, calls, "不收图片"
                if e.fatal or not e.retry or attempt == 3:
                    raise
                live and live(f"\n[{e}，{[10, 30, 90][attempt]} 秒后重试]\n")
                time.sleep([10, 30, 90][attempt])
        answers.append(reply["text"])
        calls.append({k: reply[k] for k in ("usage", "finish", "truncated", "seconds", "thinking_chars")})
        messages.append(dict(role="assistant", content=reply["text"]))
        if reply["truncated"]:
            return answers, calls, "截断"
    return answers, calls, None


def exam(folder, profile, key, *, stop=lambda: False, progress=lambda *a: None):
    folder = Path(folder)
    items = catalog()["items"]
    for n, row in enumerate(items, 1):
        out = folder / "答卷" / f"{row['id']}.json"
        if out.exists():
            continue
        if stop():
            return "已暂停"
        item = read(ITEMS / f"{row['id']}.json")
        progress(n, len(items), row["id"], "")
        buf = []
        def live(text):
            buf.append(text)
            progress(n, len(items), row["id"], "".join(buf)[-600:])
        started = datetime.now().isoformat(timespec="seconds")
        try:
            answers, calls, failure = ask_item(item, profile, key, stop, live)
            error = None
        except api.ApiError as e:
            if e.fatal:
                info = read(folder / "考试信息.json"); info["status"] = "已停下：" + str(e)
                write(folder / "考试信息.json", info)
                return "已停下：" + str(e)
            answers, calls, failure, error = [], [], "没答完", str(e)
        write(out, dict(id=row["id"], started=started, answers=answers, calls=calls, failure=failure, error=error,
                        seconds=sum(c["seconds"] for c in calls),
                        output_tokens=_sum(calls, "output_tokens"), input_tokens=_sum(calls, "input_tokens")))
    info = read(folder / "考试信息.json"); info["status"] = "判分中"; info["ended"] = datetime.now().isoformat(timespec="seconds")
    write(folder / "考试信息.json", info)
    grade(folder)
    return "已交卷"


def _sum(calls, key):
    vals = [c["usage"].get(key) for c in calls]
    return sum(v for v in vals if isinstance(v, int)) if any(isinstance(v, int) for v in vals) else None


_LOCK = threading.RLock()     # 同一时间只判一场、只改一份成绩，免得重判和终审互相盖掉


def total_of(result):
    r = result.get("人工终审")
    if r and isinstance(r.get("分数"), (int, float)):
        result["合计"] = round(result["卷面分"] / 2 + r["分数"] / 2, 2)
        result["合计说明"] = "合计 = 卷面分 × ½ + 人工终审分 × ½"
    return result


def grade(folder):
    with _LOCK:
        return _grade(folder)


def _grade(folder):
    folder = Path(folder)
    cat = catalog()
    docker = docker_status()
    rows, sections = [], {}
    for row in cat["items"]:
        rec_path = folder / "答卷" / f"{row['id']}.json"
        doc = J.load(ANSWERS / f"{row['id']}.json")
        weight = Fraction(row["weight"])
        r = dict(id=row["id"], section=row["section"], title=row["title"], weight=row["weight"], ratio=0.0, tags=[])
        if not rec_path.exists():
            r.update(reason="没考")
            r["tags"].append("没考")
        else:
            rec = read(rec_path)
            r.update(seconds=rec.get("seconds"), output_tokens=rec.get("output_tokens"), input_tokens=rec.get("input_tokens"))
            if rec.get("failure"):
                r.update(reason=rec.get("error") or {"截断": "输出被截断，按 0 分", "不收图片": "模型不收图片（接口报 400），按 0 分"}.get(rec["failure"], rec["failure"]))
                r["tags"].append(rec["failure"])
            elif doc["family"] in DOCKER_FAMILIES and not docker["ok"]:
                r.update(reason="要在 Docker 里判，这台电脑没准备好，先记未判", ungraded=True)
                r["tags"].append("未判")
            else:
                try:
                    res = J.check(doc, rec["answers"])
                    maximum = res.get("maximum", 100) or 100
                    ratio = max(0.0, min(1.0, float(res["score"]) / float(maximum)))
                    r.update(ratio=ratio, reason=res.get("reason", ""))
                    if res.get("failure") == "format":
                        r["tags"].append("格式没过（可人工复核）")
                    if res.get("format_repaired"):
                        r["tags"].append("已剥掉答卷外层格式")
                except Exception as e:  # 判卷程序出错不拖垮整场，标出来
                    r.update(reason=f"判卷出错：{type(e).__name__}: {str(e)[:200]}", ungraded=True)
                    r["tags"].append("未判")
        r["points"] = float(weight) * r["ratio"]
        rows.append(r)
        s = sections.setdefault(row["section"], dict(points=0.0, full=Fraction(0)))
        s["points"] += r["points"]; s["full"] += weight
    full = sum(Fraction(r["weight"]) for r in rows)
    got = sum(r["points"] for r in rows)
    old = read(folder / "成绩.json") if (folder / "成绩.json").exists() else {}
    result = {"卷面分": round(got / float(full) * 100, 2), "满分": 100,
              "说明": "卷面分 = 各题得分率 × 题目分值，加总后折成百分制。不限时，也不算效率分，所以不能和作者的正式榜直接比。",
              "未判题数": sum(1 for r in rows if r.get("ungraded")),
              "分区": {k: dict(得分=round(v["points"], 3), 满分=round(float(v["full"]), 3),
                              百分比=round(v["points"] / float(v["full"]) * 100, 1)) for k, v in sections.items()},
              "用量": dict(输出token=sum(r.get("output_tokens") or 0 for r in rows),
                         输入token=sum(r.get("input_tokens") or 0 for r in rows),
                         用时秒=round(sum(r.get("seconds") or 0 for r in rows), 1)),
              "人工终审": old.get("人工终审"),
              "官方参考分": None,
              "逐题": rows}
    total_of(result)
    write(folder / "成绩.json", result)
    info = read(folder / "考试信息.json")
    if info.get("status") in ("判分中", "已交卷"):
        info["status"] = "已交卷"
        write(folder / "考试信息.json", info)
    return result


def review(folder, score, comment):
    folder = Path(folder)
    if not (isinstance(score, (int, float)) and 0 <= score <= 100):
        raise ValueError("人工终审分要在 0 到 100 之间")
    with _LOCK:
        result = read(folder / "成绩.json")
        result["人工终审"] = dict(分数=score, 评语=comment, 时间=datetime.now().isoformat(timespec="seconds"))
        total_of(result)
        write(folder / "成绩.json", result)
    return result
