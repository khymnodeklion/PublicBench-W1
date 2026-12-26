"""在隔离容器内运行原版隐藏测试，提交代码使用另一身份和单独的输入管道。"""
import ast
import builtins
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
from types import ModuleType


def wire(value):
    if type(value) in (str, int, float, bool) or value is None:
        return value
    if type(value) in (list, tuple, dict):
        items = [[wire(k), wire(v)] for k, v in value.items()] if type(value) is dict else [wire(v) for v in value]
        return [type(value).__name__, items]
    raise TypeError("unsupported return type")


def unpack(value):
    if not isinstance(value, list):
        return value
    kind, items = value
    if kind == "dict":
        return {unpack(k): unpack(v) for k, v in items}
    if kind not in ("list", "tuple"):
        raise ValueError("invalid result type")
    return (tuple if kind == "tuple" else list)(unpack(v) for v in items)


def worker():
    import importlib
    incoming = sys.stdin.buffer
    outgoing = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
    sys.stdin = open(os.devnull)
    public = json.loads(incoming.readline())
    files = public["files"]
    for name, data in files.items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("invalid submission path")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
    sys.path.insert(0, os.getcwd())
    namespace = None
    for line in incoming:
        try:
            module, name, args, kwargs = json.loads(line)
            args, kwargs = unpack(args), unpack(kwargs)
            if public["plain"]:
                if namespace is None:
                    namespace = {"__name__": "__main__", "__file__": "candidate.py"}
                    exec(compile(files["candidate.py"], "candidate.py", "exec"), namespace)
                if name not in namespace:
                    raise NameError(f"name {name!r} is not defined")
                function = namespace[name]
            else:
                function = getattr(importlib.import_module(module), name)
            result = function(*args, **kwargs)
            reply = ["ok", wire(result), wire(args), wire(kwargs)]
        except BaseException as error:
            reply = ["error", type(error).__name__, str(error)[:300]]
        outgoing.write(json.dumps(reply, allow_nan=False, separators=(",", ":")).encode() + b"\n")


class Calls:
    def __init__(self, process):
        self.process = process

    def function(self, module, name):
        def call(*args, **kwargs):
            stream = self.process
            stream.stdin.write(json.dumps([module, name, wire(args), wire(kwargs)],
                                          separators=(",", ":")).encode() + b"\n")
            stream.stdin.flush()
            line = stream.stdout.readline(4 * 1024 * 1024 + 1)
            if not line.endswith(b"\n"):
                raise RuntimeError("submission stopped or exceeded its output limit")
            status, *parts = json.loads(line)
            if status == "error":
                errors = {e.__name__: e for e in (ValueError, TypeError, KeyError, IndexError, AttributeError,
                          ZeroDivisionError, OverflowError, AssertionError, FileNotFoundError, RuntimeError)}
                raise errors.get(parts[0], RuntimeError)(str(parts[1])[:300])
            if status != "ok" or len(parts) != 3:
                raise ValueError("invalid submission result")
            result, after, named = map(unpack, parts)
            for before, new in [*zip(args, after), *((value, named[k]) for k, value in kwargs.items())]:
                if type(before) is list and type(new) is list:
                    before[:] = new
                elif type(before) is dict and type(new) is dict:
                    before.clear()
                    before.update(new)
            return result
        return call


def setup_proxies(room, job, calls):
    if job["plain"]:
        # 名字取自原测试。教师解释器只执行自己写的转发函数。
        names = sorted({n.func.id for n in ast.walk(ast.parse(job["tests"])) if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Name) and not hasattr(builtins, n.func.id)})
        lines = ["from _hall_calls import function"]
        lines.extend(f"{name} = function('candidate', {name!r})" for name in names)
        (room / "candidate.py").write_text("\n".join(lines), encoding="utf-8")
        (room / "tests.py").write_text(job["tests"], encoding="utf-8")
        return
    modules = {}
    for filename in job["files"]:
        path = PurePosixPath(filename)
        if path.suffix != ".py":
            continue
        parts = list(path.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        if not parts or parts[0] in sys.stdlib_module_names or parts[0].startswith("_hall"):
            continue
        if any(not part.isidentifier() for part in parts):
            continue
        name = ".".join(parts)
        mod = ModuleType(name)
        if path.stem == "__init__":
            mod.__path__ = []
        def lookup(attr, source=name):
            if attr.startswith("__"):
                raise AttributeError(attr)
            return calls.function(source, attr)
        mod.__getattr__ = lookup
        sys.modules[name] = mod
        modules[name] = mod
    for name, mod in modules.items():
        parent, dot, leaf = name.rpartition(".")
        if dot and parent in modules:
            setattr(modules[parent], leaf, mod)


def supervise():
    # 每个子进程都经 exec 重新启动，子进程拿到的第一个消息只含其交卷文件。
    if os.geteuid() != 0:
        raise RuntimeError("grade supervisor requires a separate uid")
    job = json.loads(sys.stdin.buffer.readline())
    room = Path(tempfile.mkdtemp())
    os.chdir(room)
    source = job.pop("worker_source")
    child = subprocess.Popen([sys.executable, "-IBu", "-c", source, "submission"],
                             cwd="/room", user=65534, group=65534, extra_groups=[],
                             close_fds=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        child.stdin.write(json.dumps({"files": job["files"], "plain": job["plain"]}).encode() + b"\n")
        child.stdin.flush()
        calls = Calls(child)
        relay = ModuleType("_hall_calls")
        relay.function = calls.function
        sys.modules[relay.__name__] = relay
        setup_proxies(room, job, calls)
        print("HALL_GRADE_READY", flush=True)
        runner = str(room / "run.py")
        exec(compile(job["runner"], runner, "exec"), {"__name__": "__main__", "__file__": runner})
    finally:
        child.kill()
        child.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["submission"]:
        worker()
    else:
        supervise()
