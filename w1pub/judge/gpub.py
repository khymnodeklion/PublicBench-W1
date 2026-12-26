"""进阶题（12 月 21 日给公开版出的十道）的判法：把答卷原样写进一个临时文件，交给这道题自己的 判分.py。
判分.py 和出题时是同一份，没改过；它只用标准库，判完在最后一行打印一行 JSON。"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ._pre import as_json, one_object

FILES = Path(__file__).resolve().parent / "gpub_files"
FENCE = re.compile(r"^```[ \t]*json[^\n]*\n(.*?)^```[ \t]*$", re.M | re.S | re.I)


def pick(text):
    """题末写的是：把 JSON 对象放进回答里唯一的一个 ```json 代码块，代码块外面可以写说明。就照这句取。
    没写代码块的，按考场同一套规则：整段回答里只能有一个 JSON 对象。"""
    blocks = FENCE.findall(text)
    if len(blocks) == 1:
        return blocks[0].strip(), None
    if len(blocks) > 1:
        return None, "回答里有不止一个 ```json 代码块"
    clean, _ = one_object(text)
    return (clean, None) if as_json(clean) is not None else (None, "没有唯一可判的 JSON 对象")


def judge(clean, answers, cfg):
    clean, why = pick(answers[-1])
    if clean is None:
        return dict(score=0, maximum=100, failure="format", reason=why)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    with tempfile.TemporaryDirectory() as tmp:
        paper = Path(tmp) / "答卷.json"
        paper.write_bytes(clean.encode("utf-8"))
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "判分.py", str(paper)], cwd=FILES / cfg["key"],
                              capture_output=True, timeout=300, env=env)
    lines = [ln for ln in done.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    try:
        said = json.loads(lines[-1]) if lines else None
    except ValueError:
        said = None
    if done.returncode == 0 and isinstance(said, dict) and said.get("状态") == "已判" and "得分" in said:
        why = "；".join(f"{x.get('项')} {x.get('类别')} {x.get('得')}/{x.get('满')}" for x in said.get("明细", []))
        return dict(score=said["得分"], maximum=said.get("满分", 100), reason=why)
    if done.returncode == 1 and isinstance(said, dict) and said.get("状态") == "拒收":
        return dict(score=0, maximum=100, failure="format", reason="整份拒收：" + str(said.get("说明"))[:200])
    raise RuntimeError(f"判分程序没给出能用的结果（退出码 {done.returncode}）：{done.stderr.decode('utf-8', 'replace')[:200]}")
