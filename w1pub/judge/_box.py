# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import subprocess
import shutil
from contextvars import ContextVar
import asyncio
from pathlib import Path
import re
import uuid
import json
from types import FunctionType
from time import monotonic
import threading


PYTHON = 'python:3.13.15-alpine'


NODE = 'node:24-alpine'


BROWSER = 'modelbench-browser:1'


LIMIT = 64 * 1024 * 1024


_stop = ContextVar('isolation_stop', default=None)


def check_stop():
    event = _stop.get()
    if event is not None and event.is_set():
        raise asyncio.CancelledError()


class IsolationError(RuntimeError):
    pass


def with_globals(fn, **bindings):
    copy = FunctionType(fn.__code__, {**fn.__globals__, **bindings}, fn.__name__, fn.__defaults__, fn.__closure__)
    copy.__kwdefaults__ = fn.__kwdefaults__
    return copy


def docker():
    exe = shutil.which('docker')
    if not exe:
        raise IsolationError('找不到 Docker，无法安全启动考生或交卷程序')
    return exe


def image_ready(image):
    try:
        check = subprocess.run([docker(), 'image', 'inspect', '--format', '{{.Os}}', image], capture_output=True, timeout=12)
        return check.returncode == 0 and check.stdout.strip() == b'linux'
    except (OSError, subprocess.TimeoutExpired, IsolationError):
        return False


def check_image_name(image):
    if not isinstance(image, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_./:@-]*', image):
        raise IsolationError('隔离镜像名无效')


def command(image, argv, *, supervisor=False, seconds=300, agent_room=False):
    check_image_name(image)
    name = 'hall-' + uuid.uuid4().hex
    capabilities = ['--cap-add=SETUID', '--cap-add=SETGID', '--cap-add=KILL'] if supervisor else []
    args = [docker(), 'run', '--rm', '-i', '--pull=never', '--name', name, '--network=bridge' if agent_room else '--network=none', '--read-only', '--cap-drop=ALL', *capabilities, '--security-opt=no-new-privileges', '--user', '0:0' if supervisor else '65534:65534', '--pids-limit=192', '--memory=1g', '--cpus=2', '--log-driver=none', '--shm-size=128m', '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m,mode=1777', '--tmpfs', '/room:rw,nosuid,nodev,size=192m,uid=65534,gid=65534,mode=711', '--workdir', '/tmp' if supervisor else '/room', '--env', 'HOME=/tmp', '--env', 'LANG=C.UTF-8', '--entrypoint', 'timeout', image, '-s', 'KILL', str(max(1, int(seconds))), *argv]
    return (name, args)


def remove(name):
    try:
        subprocess.run([docker(), 'rm', '-f', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run(image, argv, data=b'', *, timeout=90):
    check_stop()
    name, args = command(image, argv, seconds=timeout)
    return run_command(name, args, argv, data, timeout=timeout + 5)


def run_command(name, args, argv, data, *, timeout):
    check_stop()
    try:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise IsolationError(f'无法启动隔离环境：{exc}') from exc
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()

    def read(stream, out, limit):
        with stream:
            while (block := stream.read(65536)):
                if len(out) + len(block) > limit:
                    overflow.set()
                    proc.kill()
                    break
                out.extend(block)

    def write():
        try:
            with proc.stdin:
                proc.stdin.write(data)
        except OSError:
            pass
    threads = [threading.Thread(target=read, args=(proc.stdout, buffers[0], LIMIT), daemon=True), threading.Thread(target=read, args=(proc.stderr, buffers[1], 1 << 20), daemon=True), threading.Thread(target=write, daemon=True)]
    for thread in threads:
        thread.start()
    try:
        if _stop.get() is None:
            proc.wait(timeout=timeout)
        else:
            deadline = monotonic() + timeout
            while True:
                check_stop()
                try:
                    proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    if monotonic() >= deadline:
                        raise
    finally:
        if proc.poll() is None or overflow.is_set() or (_stop.get() is not None and _stop.get().is_set()):
            if proc.poll() is None:
                proc.kill()
            remove(name)
        proc.wait()
        for thread in threads:
            thread.join()
    check_stop()
    if overflow.is_set():
        raise ValueError('交卷程序的输出超过容量')
    if proc.returncode in (125, 126, 127):
        raise IsolationError(f"隔离环境无法启动指定程序：{bytes(buffers[1])[-400:].decode(errors='replace')}")
    return subprocess.CompletedProcess(argv, proc.returncode, bytes(buffers[0]), bytes(buffers[1]))


def encode(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')


class GradingProcess:

    def __init__(self, proc, name):
        self.proc, self.name = (proc, name)

    def __getattr__(self, key):
        return getattr(self.proc, key)

    def kill(self):
        if self.proc.returncode is None:
            self.proc.kill()

    async def wait(self):
        try:
            code = await self.proc.wait()
        except asyncio.CancelledError:
            if _stop.get() is not None:
                self.kill()
                await asyncio.to_thread(remove, self.name)
            raise
        if code or (_stop.get() is not None and _stop.get().is_set()):
            await asyncio.to_thread(remove, self.name)
        check_stop()
        if code == 125:
            raise IsolationError('Docker 未能启动判卷容器')
        return code

    async def communicate(self, data):
        try:
            out, err = await self.proc.communicate(data)
            if self.proc.returncode == 125:
                raise IsolationError('Docker 未能启动判卷容器：' + err[-400:].decode(errors='replace'))
            return (out, err)
        except BaseException:
            self.kill()
            await asyncio.to_thread(remove, self.name)
            raise


class GradingLoop:

    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def create_subprocess_exec(self, _python, _isolated, runner, *, cwd, **kwargs):
        check_stop()
        root = Path(cwd)
        script = Path(runner).name
        plain = script == 'run.py'
        files = {p.relative_to(root).as_posix(): p.read_text(encoding='utf-8') for p in root.rglob('*') if p.is_file() and p.name != script and (not (plain and p.name == 'tests.py'))}
        job = {'runner': (root / script).read_text(encoding='utf-8'), 'files': files, 'plain': plain, 'tests': (root / 'tests.py').read_text(encoding='utf-8') if plain else ''}
        source = Path(__file__).with_name('grade_room.py').read_text(encoding='utf-8')
        job['worker_source'] = source
        name, args = command(PYTHON, ['python', '-IBu', '-c', source], supervisor=True)
        proc = await asyncio.create_subprocess_exec(*args, **kwargs)
        handle = GradingProcess(proc, name)
        try:
            check_stop()
            proc.stdin.write(encode(job) + b'\n')
            await proc.stdin.drain()
            if await asyncio.wait_for(proc.stdout.readline(), 20) != b'HALL_GRADE_READY\n':
                raise IsolationError('隔离判卷器未就绪，已停止本题')
        except BaseException:
            handle.kill()
            await handle.wait()
            raise
        return handle


