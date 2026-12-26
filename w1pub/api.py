"""调模型。两种接口：OpenAI 兼容（本地 LM Studio / Ollama / llama.cpp、OpenRouter、DeepSeek、OpenAI 等）和 Anthropic。
都用流式，边收边记：只要一直有输出就一直等（不限时）；长时间一个字都没有才算卡住。"""
import base64
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

QUIET_LIMIT_S = 20 * 60   # 20 分钟收不到任何内容，算卡住
ITEMS = Path(__file__).resolve().parents[1] / "items"


class ApiError(Exception):
    def __init__(self, text, *, fatal=False, retry=False, timeout=False, status=None):
        super().__init__(text)
        self.fatal = fatal
        self.retry = retry
        self.timeout = timeout   # 超过本题限时（只有合作版按考场限时才会出现）
        self.status = status     # 接口回的 HTTP 状态码，有的话


def scrub(text, key=""):
    """错误信息里去掉 key：有的服务会把请求头原样回显，不能让它进考试记录。"""
    text = str(text)
    if key and len(key) >= 4:
        text = text.replace(key, "***")
    return re.sub(r"(?i)(bearer\s+|x-api-key[\"':=\s]+|\b(?:sk|key)-)[A-Za-z0-9._\-]{8,}", r"\1***", text)


def check_url(base_url):
    u = urlparse(base_url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ApiError("接口地址要以 http:// 或 https:// 开头", fatal=True)
    if u.username or u.password or u.query:
        raise ApiError("接口地址里不要带用户名、密码或问号后面的参数；key 请填在 key 一栏", fatal=True)


def same_endpoint(a, b):
    """记住的 key 按「协议 + 主机 + 端口 + 路径」认，不同端口、不同路径的服务不混用。"""
    return endpoint_id(a) == endpoint_id(b)


def endpoint_id(base_url):
    u = urlparse((base_url or "").strip())
    port = u.port or (443 if u.scheme == "https" else 80)
    return f"{u.scheme}://{(u.hostname or '').lower()}:{port}{u.path.rstrip('/')}"


def is_local(base_url):
    host = (urlparse(base_url).hostname or "").lower()
    if host in ("localhost", "host.docker.internal") or host.endswith((".local", ".lan")):
        return True
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(host)) if host else None
    except (OSError, ValueError):
        return False
    return bool(ip and (ip.is_private or ip.is_loopback))


def style_of(base_url):
    return "anthropic" if "anthropic.com" in (urlparse(base_url).hostname or "") else "openai"


def _image(part, style):
    data = base64.b64encode((ITEMS / part["file"]).read_bytes()).decode()
    if style == "anthropic":
        return {"type": "image", "source": {"type": "base64", "media_type": part["media_type"], "data": data}}
    return {"type": "image_url", "image_url": {"url": f"data:{part['media_type']};base64,{data}"}}


def content(value, style):
    if isinstance(value, str):
        return value
    out = []
    for part in value:
        if part.get("type") == "image":
            out.append(_image(part, style))
        else:
            out.append({"type": "text", "text": part["text"]})
    return out


def models(base_url, key):
    """本地服务能列出已加载的模型，就自动填上。"""
    check_url(base_url)
    url = base_url.rstrip("/") + "/models"
    req = urllib.request.Request(url, headers=_headers(base_url, key, json_body=False))
    with urllib.request.urlopen(req, timeout=8, context=_ctx()) as r:
        data = json.loads(r.read().decode("utf-8"))
    return [m.get("id") for m in data.get("data", []) if m.get("id")]


def _ctx():
    return ssl.create_default_context()


def _headers(base_url, key, json_body=True):
    h = {"Accept": "text/event-stream" if json_body else "application/json", "User-Agent": "w1-public-bench/0.1"}
    if json_body:
        h["Content-Type"] = "application/json"
    if style_of(base_url) == "anthropic":
        h["anthropic-version"] = "2023-06-01"
        if key:
            h["x-api-key"] = key
    elif key:
        h["Authorization"] = "Bearer " + key
    return h


def ask(base_url, key, model, system, messages, **kw):
    """发一次请求（见 _ask）。出错信息先去掉 key 再往外报。"""
    try:
        return _ask(base_url, key, model, system, messages, **kw)
    except ApiError as e:
        raise ApiError(scrub(e, key), fatal=e.fatal, retry=e.retry, timeout=e.timeout, status=e.status) from None


def _ask(base_url, key, model, system, messages, *, max_tokens=None, on_text=None, stop=None, deadline=None):
    """发一次请求。messages 里 content 已经是对应接口的格式。返回 dict(text, usage, finish, seconds)。
    deadline 是 time.monotonic() 的时刻：到点还没答完就断开，按超时处理。"""
    check_url(base_url)
    style = style_of(base_url)
    if style == "anthropic":
        url = base_url.rstrip("/") + "/v1/messages" if not base_url.rstrip("/").endswith("/v1") else base_url.rstrip("/") + "/messages"
        body = {"model": model, "system": system, "messages": messages, "stream": True,
                "max_tokens": max_tokens or 32000}
    else:
        url = base_url.rstrip("/") + "/chat/completions"
        body = {"model": model, "messages": [{"role": "system", "content": system}, *messages], "stream": True,
                "stream_options": {"include_usage": True}}
        if max_tokens:
            body["max_tokens"] = max_tokens
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=_headers(base_url, key), method="POST")
    start = time.monotonic()
    wait = QUIET_LIMIT_S
    if deadline is not None:
        if deadline - start <= 0:
            raise ApiError("本题时间已用完", timeout=True)
        wait = max(1.0, min(QUIET_LIMIT_S, deadline - start))
    late = lambda: deadline is not None and time.monotonic() >= deadline - 0.5
    try:
        resp = urllib.request.urlopen(req, timeout=wait, context=_ctx())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        if e.code in (401, 403):
            raise ApiError(f"接口拒绝了这个 key（{e.code}）：{detail}", fatal=True, status=e.code)
        if e.code == 404:
            raise ApiError(f"地址或模型名不对（404）：{detail}", fatal=True, status=e.code)
        if e.code in (408, 409, 429, 500, 502, 503, 504, 529):
            raise ApiError(f"接口暂时不可用（{e.code}）：{detail}", retry=True, status=e.code)
        raise ApiError(f"接口报错（{e.code}）：{detail}", fatal=e.code == 400, status=e.code)
    except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
        if late():
            raise ApiError("超过本题限时", timeout=True)
        raise ApiError(f"连不上接口：{e}", retry=True)
    text, thinking, usage, finish = [], [], {}, None
    if "json" in (resp.headers.get("Content-Type") or "") and "event-stream" not in (resp.headers.get("Content-Type") or ""):
        return _whole(resp, style, start, on_text)
    ended = False   # 收到了正常结束的标记（[DONE]、message_stop 或结束原因）
    timer = None
    if deadline is not None:
        timer = threading.Timer(max(0.0, deadline - time.monotonic()), resp.close)
        timer.daemon = True
        timer.start()
    try:
        with resp:
            for raw in resp:
                if stop and stop():
                    raise ApiError("已手动停止", fatal=True)
                if late():
                    raise ApiError("超过本题限时", timeout=True)
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    ended = True
                    break
                try:
                    ev = json.loads(payload)
                except ValueError:
                    continue
                if style == "anthropic":
                    t = ev.get("type")
                    if t == "message_start":
                        u = ev.get("message", {}).get("usage", {})
                        usage["input_tokens"] = u.get("input_tokens")
                    elif t == "content_block_delta":
                        d = ev.get("delta", {})
                        if d.get("type") == "text_delta":
                            text.append(d.get("text", ""))
                            on_text and on_text(d.get("text", ""))
                        elif d.get("type") == "thinking_delta":
                            thinking.append(d.get("thinking", ""))
                    elif t == "message_stop":
                        ended = True
                    elif t == "message_delta":
                        finish = ev.get("delta", {}).get("stop_reason") or finish
                        u = ev.get("usage", {})
                        if u.get("output_tokens") is not None:
                            usage["output_tokens"] = u["output_tokens"]
                    elif t == "error":
                        raise ApiError("接口中途报错：" + json.dumps(ev.get("error"), ensure_ascii=False)[:300], retry=True)
                else:
                    if ev.get("error"):
                        raise ApiError("接口中途报错：" + json.dumps(ev["error"], ensure_ascii=False)[:300], retry=True)
                    for ch in ev.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content"):
                            text.append(d["content"])
                            on_text and on_text(d["content"])
                        r = d.get("reasoning_content") or d.get("reasoning")
                        if isinstance(r, str) and r:
                            thinking.append(r)
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
                    u = ev.get("usage")
                    if u:
                        usage["input_tokens"] = u.get("prompt_tokens")
                        usage["output_tokens"] = u.get("completion_tokens")
                        det = u.get("completion_tokens_details") or {}
                        if det.get("reasoning_tokens") is not None:
                            usage["reasoning_tokens"] = det["reasoning_tokens"]
    except (socket.timeout, OSError, ValueError, AttributeError) as e:
        if late():
            raise ApiError("超过本题限时", timeout=True)
        if isinstance(e, socket.timeout):
            raise ApiError(f"{QUIET_LIMIT_S // 60} 分钟没有任何输出，按卡住处理")
        raise ApiError(f"连接中断：{type(e).__name__} {e}", retry=True)
    finally:
        if timer:
            timer.cancel()
    if late() and finish is None:
        raise ApiError("超过本题限时", timeout=True)
    if not ended and finish is None:
        raise ApiError("接口的回复没有正常结束（流中途断了），这一份不算数", retry=True)
    seconds = time.monotonic() - start
    truncated = finish in ("length", "max_tokens")
    return dict(text="".join(text), usage=usage, finish=finish, truncated=truncated, seconds=seconds,
                thinking_chars=sum(map(len, thinking)))


def _whole(resp, style, start, on_text):
    """接口没按流式回，而是一次给了整段 JSON：照样读出答案。"""
    with resp:
        try:
            doc = json.loads(resp.read().decode("utf-8", "replace"))
        except ValueError:
            raise ApiError("接口回的内容看不懂（不是流式，也不是 JSON）", fatal=True)
    if doc.get("error"):
        raise ApiError("接口报错：" + json.dumps(doc["error"], ensure_ascii=False)[:300], fatal=True)
    if style == "anthropic":
        text = "".join(b.get("text", "") for b in doc.get("content") or [] if b.get("type") == "text")
        finish, u = doc.get("stop_reason"), doc.get("usage") or {}
        usage = {"input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens")}
    else:
        ch = (doc.get("choices") or [{}])[0]
        text = ((ch.get("message") or {}).get("content")) or ""
        finish, u = ch.get("finish_reason"), doc.get("usage") or {}
        usage = {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")}
    if finish is None and not text:
        raise ApiError("接口回了空内容，也没说为什么结束", retry=True)
    on_text and text and on_text(text)
    return dict(text=text, usage=usage, finish=finish or "stop", truncated=finish in ("length", "max_tokens"),
                seconds=time.monotonic() - start, thinking_chars=0)
