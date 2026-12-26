"""双击「开始考试」后跑的就是这里：在本机开一个只有自己能打开的网页，选模型、填 key、点开始。"""
import sys

if sys.version_info < (3, 11):
    print("需要 Python 3.11 或更新的版本（推荐 3.13）。现在是 " + sys.version.split()[0] + "。请到 https://www.python.org/downloads/ 安装新版本。")
    sys.exit(1)

import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import EDITION, api, run

HERE = Path(__file__).resolve().parent
TOKEN = secrets.token_hex(16)
KEYS = Path.home() / ".w1-public-bench" / "keys.json"   # 只有勾了「记住」才写，放在用户目录，不在题库文件夹里
STATE = dict(job=None, progress=None, docker=None)
LOCK = threading.Lock()


def saved_keys():
    try:
        return json.loads(KEYS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember(base_url, key):
    """按「协议 + 主机 + 端口 + 路径」记，换了端口或路径的服务不会拿到这把 key。"""
    data = saved_keys()
    data[api.endpoint_id(base_url)] = key
    KEYS.parent.mkdir(parents=True, exist_ok=True)
    KEYS.write_text(json.dumps(data), encoding="utf-8")
    try:
        KEYS.chmod(0o600)          # Mac / Linux 上只让自己读；Windows 上用户目录本来就只有自己能读
    except OSError:
        pass


def forget(base_url=None):
    data = saved_keys()
    if base_url:
        data.pop(api.endpoint_id(base_url), None)
    else:
        data = {}
    KEYS.parent.mkdir(parents=True, exist_ok=True)
    KEYS.write_text(json.dumps(data), encoding="utf-8")


def saved_key(base_url):
    return saved_keys().get(api.endpoint_id(base_url), "")


def baseline():
    """作者试考的参照成绩（w1pub/基准线.json），没有就空着。"""
    try:
        return json.loads((HERE / "基准线.json").read_text(encoding="utf-8")).get("rows", [])
    except (OSError, ValueError):
        return []


def estimate(profile):
    if api.is_local(profile["base_url"]):
        return dict(paid=False, text="本地模型，不花钱。")
    price = profile.get("price") or {}
    cat = run.catalog()
    chars = cat.get("chars", 0)
    n = len(cat["items"])
    if not price.get("input") and not price.get("output"):
        return dict(paid=True, text="这个模型的价格表里没有（价格未填）。按量计费的接口会产生费用，确认后开始。")
    turns = sum(i.get("turns", 1) for i in cat["items"])
    inp = chars / 1.3 / 1e6 * price.get("input", 0)
    low = inp + turns * 1500 / 1e6 * price.get("output", 0)
    high = inp * 1.5 + turns * 8000 / 1e6 * price.get("output", 0)
    cur = profile.get("currency") or "USD"
    return dict(paid=True, text=f"粗估这一整场约 {low:.2f}–{high:.2f} {cur}（按题面长度和每轮 1500–8000 输出 token 估，"
                                f"会思考的模型通常偏高一端；价格是模型表里 {run.models_as_of()} 的公开价）。确认后开始。")


def start_job(folder, profile, key):
    stop = threading.Event()

    def progress(n, total, item, tail):
        STATE["progress"] = dict(n=n, total=total, item=item, tail=tail, folder=Path(folder).name)

    def work():
        try:
            msg = run.exam(folder, profile, key, stop=stop.is_set, progress=progress)
        except Exception as e:
            msg = f"出错停下：{type(e).__name__}: {e}"
        STATE["job"] = dict(STATE["job"], running=False, message=msg)

    STATE["job"] = dict(folder=Path(folder).name, running=True, stop=stop, message="考试中")
    threading.Thread(target=work, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _here(self):
        """只认本机地址打开的页面：别的网页借域名解析或跨站请求打过来，一律不理。"""
        port = self.server.server_address[1]
        ok = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in ok:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in ok}

    def _ok(self):
        return self._here() and secrets.compare_digest(self.headers.get("X-W1") or "", TOKEN)

    def do_GET(self):
        u = urlparse(self.path)
        if not self._here():
            return self._send(403, {"error": "只能从本机地址打开"})
        if u.path == "/":
            html = (HERE / "web" / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN).replace("__EDITION__", EDITION)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if not self._ok():
            return self._send(403, {"error": "forbidden"})
        if u.path == "/api/state":
            job = STATE["job"]
            return self._send(200, dict(models=json.loads((HERE / "models.json").read_text(encoding="utf-8")),
                                        runs=run.runs(), docker=STATE["docker"] or run.docker_status(),
                                        job=job and {k: v for k, v in job.items() if k != "stop"},
                                        progress=STATE["progress"], saved=sorted(saved_keys()), baseline=baseline()))
        if u.path == "/api/result":
            rid = parse_qs(u.query).get("id", [""])[0]
            folder = run.RESULTS / Path(rid).name
            if not (folder / "考试信息.json").exists():
                return self._send(404, {"error": "没有这场"})
            score = run.read(folder / "成绩.json") if (folder / "成绩.json").exists() else None
            return self._send(200, dict(info=run.read(folder / "考试信息.json"), score=score))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._ok():
            return self._send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            return self._send(413, {"error": "请求太大"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "请求看不懂"})
        p = urlparse(self.path).path
        try:
            if p == "/api/local-models":
                return self._send(200, dict(models=api.models(body["base_url"], body.get("key") or saved_key(body["base_url"]))))
            if p == "/api/estimate":
                return self._send(200, estimate(body["profile"]))
            if p == "/api/docker/check":
                STATE["docker"] = run.docker_status()
                return self._send(200, STATE["docker"])
            if p == "/api/docker/prepare":
                text = run.prepare_images()
                STATE["docker"] = run.docker_status()
                return self._send(200, dict(text=text, docker=STATE["docker"]))
            if p in ("/api/start", "/api/resume"):
                with LOCK:
                    if STATE["job"] and STATE["job"].get("running"):
                        return self._send(409, {"error": "已经有一场在考"})
                    profile = body.get("profile")
                    key = body.get("key") or ""
                    if p == "/api/resume":
                        folder = run.RESULTS / Path(body["id"]).name
                        info = run.read(folder / "考试信息.json")
                        profile = dict(base_url=info["endpoint"], model=info["model"], name=info["name"],
                                       price=info.get("price"), currency=info.get("currency"),
                                       max_output_tokens=info.get("max_output_tokens"))
                    else:
                        if not profile.get("base_url") or not profile.get("model"):
                            return self._send(400, {"error": "请先选模型（地址和模型名都要有）"})
                        api.check_url(profile["base_url"])
                        folder = None
                    if not key:
                        key = saved_key(profile["base_url"])
                    if not key and not api.is_local(profile["base_url"]):
                        return self._send(400, {"error": "云端模型要填 key"})
                    if folder is None:      # 先核对完再建这场的文件夹，免得留下空场
                        folder = run.new_run(profile)
                    if body.get("remember") and body.get("key"):
                        remember(profile["base_url"], body["key"])
                    start_job(folder, profile, key)
                    return self._send(200, dict(id=folder.name))
            if p == "/api/stop":
                if STATE["job"] and STATE["job"].get("running"):
                    STATE["job"]["stop"].set()
                return self._send(200, {"ok": True})
            if p == "/api/forget":
                forget(body.get("base_url"))
                return self._send(200, {"ok": True})
            if p == "/api/regrade":
                folder = run.RESULTS / Path(body["id"]).name
                job = STATE["job"]
                if job and job.get("running") and job.get("folder") == folder.name:
                    return self._send(409, {"error": "这场还在考，考完再判"})
                return self._send(200, run.grade(folder))
            if p == "/api/review":
                folder = run.RESULTS / Path(body["id"]).name
                return self._send(200, run.review(folder, float(body["score"]), str(body.get("comment", ""))[:2000]))
        except api.ApiError as e:
            return self._send(400, {"error": str(e)})
        except (KeyError, ValueError, OSError) as e:
            return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        return self._send(404, {"error": "not found"})


def main():
    for stream in (sys.stdout, sys.stderr):      # 英文版 Windows 把输出重定向到文件时默认 cp1252，中文会让程序直接退出
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    nums = [a for a in sys.argv[1:] if a.isdigit()]
    port = int(nums[0]) if nums else 0
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        print(f"端口 {port} 用不了（{e}）。换一个端口，或者不写端口让它自己挑。")
        sys.exit(1)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"{EDITION}\n已在本机打开：{url}\n关掉这个窗口就停止。")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
