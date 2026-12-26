# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import field
from dataclasses import dataclass
import math
from typing import Any
import ast
import asyncio
import weakref
import os
from pathlib import Path
import signal
import sys
import secrets
import json
import tempfile
import re
from pathlib import PurePosixPath
from collections import Counter
import difflib
from . import content as C


@dataclass
class Grade:
    score: float
    detail: str
    metrics: dict = field(default_factory=dict)
    feedback: str | None = None
    checks: dict = field(default_factory=dict)
    mistakes: dict = field(default_factory=dict)


CURRENCY = '$'


def ok(v) -> bool:
    return v is not None and (not (isinstance(v, float) and math.isnan(v)))


def fmt(v, kind: str) -> str:
    if not ok(v):
        return '–'
    if kind == 'pct':
        return f'{v * 100:.0f}%'
    if kind == 's':
        return f'{v:.2f}s'
    if kind == 'money':
        return f'{CURRENCY}{v:.4f}' if v < 1 else f'{CURRENCY}{v:.2f}'
    if kind == 'int':
        return f'{v:.0f}'
    if kind == 'mb':
        return f'{v / 1024:.1f} GB' if v >= 1024 else f'{v:.0f} MB'
    if kind == 'delta':
        return f'{v * 100:+.0f}'
    if kind == 'num':
        return f'{v:.3g}'
    return str(v)


@dataclass
class Completion:
    text: str
    latency_s: float | None = None
    ttft_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    tokens_estimated: bool = False
    cost: float | None = None
    reasoning_chars: int | None = None
    stop_reason: str | None = None
    simulated: bool = False
    tool_calls: list | None = None


class ProviderError(Exception):

    def __init__(self, message: str, *, status: int | None=None, retryable: bool=False, unsupported: bool=False, na_kind: str | None=None, output_room: int | None=None, window: int | None=None, unreachable: bool=False, timeout: bool=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.unsupported = unsupported
        self.na_kind = na_kind
        self.output_room = output_room
        self.window = window
        self.unreachable = unreachable
        self.timeout = timeout
        self.spent = 0.0


class Provider:
    supports_images = True
    supports_live_turns = True
    supports_native_tools = False

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name: str = cfg['name']
        self.concurrency: int = int(cfg.get('concurrency', 4))
        if 'vision' in cfg:
            self.supports_images = bool(cfg['vision'])

    async def chat(self, messages: list[dict], *, system: str | None, max_tokens: int, temperature: float, task_id: str, reference: str | None=None, suite: str | None=None, difficulty: dict | None=None) -> Completion:
        """`difficulty` ({level, capability, guess}, plus `instance` on the earlier turns of a live conversation)
        is only read by simulated models."""
        raise NotImplementedError

    async def complete(self, prompt: str, *, system: str | None, max_tokens: int, temperature: float, task_id: str, reference: str | None=None, suite: str | None=None, difficulty: dict | None=None) -> Completion:
        return await self.chat([{'role': 'user', 'content': prompt}], system=system, max_tokens=max_tokens, temperature=temperature, task_id=task_id, reference=reference, suite=suite, difficulty=difficulty)

    def check_input(self, messages: list[dict]) -> None:
        if not self.supports_images and C.messages_have_images(messages):
            raise ProviderError(f'{self.name} does not take image input', unsupported=True)

    async def aclose(self) -> None:
        pass


@dataclass
class GradeContext:
    task: Any = None
    judge: Provider | None = None
    transcript: list[dict] = field(default_factory=list)
    model: str | None = None
    tool_trace: list[dict] = field(default_factory=list)

    @property
    def question(self) -> str:
        return self.task.prompt_text if self.task is not None else ''


FORMAT_NAMES = {'whole_file': 'whole file', 'find_replace': 'find/replace', 'unified_diff': 'unified diff', 'mixed': 'mixed', 'none': 'no edit found'}


MAX_REPLY_CHARS = 400000


MAX_OPS = 200


MAX_FILE_CHARS = 400000


MAX_TOTAL_CHARS = 2000000


class EditError(Exception):

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Hunk:
    hint: int | None
    before: list[str]
    after: list[str]


@dataclass
class Op:
    fmt: str
    path: str
    line: int
    content: list[str] | None = None
    hunks: list[Hunk] = field(default_factory=list)
    old_path: str | None = None
    delete: bool = False
    weak_label: bool = False
    comment_label: bool = False
    error: EditError | None = None


FENCE_RE = re.compile('^(\\s*)(`{3,}|~{3,})(.*)$')


FR_RE = re.compile('^\\s*%%\\s*(edit|find|replace|end)\\b[ \\t:]*(.*?)\\s*$', re.I)


HUNK_RE = re.compile('^@@\\s*-(\\d+)(?:,(\\d+))?\\s+\\+\\d+(?:,\\d+)?\\s*@@')


PATH_TOKEN_RE = re.compile('(?:\\./)?([A-Za-z0-9_\\-][A-Za-z0-9_.\\-/\\\\]*\\.[A-Za-z][A-Za-z0-9]{0,7})', re.ASCII)


PATH_SCAN_RE = re.compile('(?<![A-Za-z0-9_.\\-/\\\\])(?:\\./)?([A-Za-z0-9_\\-][A-Za-z0-9_.\\-/\\\\]*\\.[A-Za-z][A-Za-z0-9]{0,7})(?![A-Za-z0-9_\\-/\\\\])', re.ASCII)


SOURCE_EXTS = {'py', 'pyi', 'json', 'md', 'yaml', 'yml', 'toml', 'txt', 'csv', 'cfg', 'ini', 'rst'}


LABEL_PREFIX_RE = re.compile('^(?:(?:the|a|new|updated|modified|changed|fixed|full|complete|final|create[sd]?|add(?:ed)?|file|filename|path|version|of)(?:\\s*[:：]\\s*|\\s+)|(?:新建|新增|新的?|修改后的?|完整的?|文件名?|路径)\\s*[:：]?\\s*)+', re.I)


PLACEHOLDER_RE = re.compile('^(rest of (the )?(file|code|module|class|function)|(the )?existing code|same as (before|above|the original)|unchanged|(everything|all) else( is| stays| remains)? unchanged|(other|remaining) (code|functions|methods|lines)( is| are| stay| remain)? unchanged)|^(其余|其他|以下|以上|剩下)的?(代码|部分|内容|函数)?(不变|省略|同上|保持不变|保持原样)|^(省略|同上|略)$', re.I)


PLACEHOLDER_HINT_RE = re.compile('\\b(existing|unchanged|same|rest|remaining|omitted|elided|snip|etc|previous code|other (code|functions|methods|lines|parts))\\b|省略|不变|同上|其余|原样|原有', re.I)


MERGE_MARKER_RE = re.compile('^(<{7}|>{7})(\\s.*)?$|^={7}$')


FOREIGN_RE = re.compile('^(<{7} SEARCH|>{7} REPLACE|\\*\\*\\* Begin Patch|\\*\\*\\* Update File:)', re.M)


def is_placeholder(line: str) -> bool:
    """A comment standing in for code the model did not write out ("# ... existing code ...")."""
    s = line.strip()
    if not s.startswith(('#', '//')):
        return False
    c = s.lstrip('#/ ').strip().strip('()[]').strip()
    if not c:
        return False
    if c.startswith(('...', '…')) or PLACEHOLDER_RE.search(c):
        return True
    return c.endswith(('...', '…')) and bool(PLACEHOLDER_HINT_RE.search(c))


def split_lines(text: str) -> list[str]:
    """Lines without terminators; a final newline does not add an empty line."""
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return lines[:-1] if lines and lines[-1] == '' else lines


def join_lines(lines: list[str]) -> str:
    return '\n'.join(lines) + '\n' if lines else ''


def _clean_path(raw: str) -> str:
    p = raw.strip().strip('`\'"*').replace('\\', '/')
    while p.startswith('./'):
        p = p[2:]
    return p


def _fenced_blocks(lines: list[str]) -> list[tuple[int, int, str, list[str]]]:
    """(opening line, closing line, info string, body) for every fenced block; an unclosed one runs to the end."""
    out, i = ([], 0)
    while i < len(lines):
        m = FENCE_RE.match(lines[i])
        if not m or (m.group(2)[0] == '`' and '`' in m.group(3)):
            i += 1
            continue
        indent, fence, info = m.groups()
        j = i + 1
        while j < len(lines):
            s = lines[j].strip()
            if s and set(s) == {fence[0]} and (len(s) >= len(fence)):
                break
            j += 1
        body = [x[len(indent):] if x.startswith(indent) else x.lstrip() for x in lines[i + 1:j]]
        out.append((i, j, info.strip(), body))
        i = j + 1
    return out


def _label_from_info(info: str) -> str | None:
    for token in info.split():
        token = re.sub('^(?:title|file|path|filename)=', '', token, flags=re.I).strip('"\'')
        token = token.split(':', 1)[1] if re.match('^[A-Za-z]+:', token) and '/' not in token.split(':', 1)[0] else token
        m = PATH_TOKEN_RE.fullmatch(token)
        if m:
            return _clean_path(m.group(1))
    return None


def _known_path(token: str, known: set[str]) -> str | None:
    p = _clean_path(token)
    if p in known:
        return p
    longer = [k for k in known if p.endswith('/' + k)]
    return longer[0] if len(longer) == 1 else None


LABEL_PUNCT = '()[]（）【】<>-–—:：,，.。;；!！*_`\'"“”‘’ \t'


def _label_from_line(line: str, known: set[str]) -> tuple[str | None, bool]:
    """Path named by the line just above a fence. Returns (path, weak). A bare label ("a/b.py",
    "File: a/b.py", "a/b.py (new file)") is strong; a sentence naming one project file ("Here is the
    updated `a/b.py`:", "修改后的a/b.py：") is weak."""
    text = line.strip().lstrip('#>').strip()
    text = re.sub('^(?:[-*+•]\\s+|\\d+[.)]\\s+)', '', text).strip().strip('*_').strip()
    text = LABEL_PREFIX_RE.sub('', text).strip().rstrip(':：').strip().strip('*`_ ')
    m = PATH_TOKEN_RE.fullmatch(text)
    if m:
        return (_clean_path(m.group(1)), False)
    found = [mm for mm in PATH_SCAN_RE.finditer(text) if '/' in mm.group(1) or mm.group(1).rsplit('.', 1)[-1].lower() in SOURCE_EXTS]
    if len({mm.group(1) for mm in found}) != 1:
        return (None, False)
    mm = found[0]
    head = text[:mm.start()].strip(LABEL_PUNCT)
    rest = (text[:mm.start()] + ' ' + text[mm.end():]).strip(LABEL_PUNCT)
    if not head and len(rest.split()) <= 3 and (len(rest) <= 24):
        return (_clean_path(mm.group(1)), False)
    path = _known_path(mm.group(1), known)
    if path:
        return (path, True)
    new = _clean_path(mm.group(1))
    folder = new.rsplit('/', 1)[0] if '/' in new else None
    if folder and any((k.startswith(folder + '/') for k in known)):
        return (new, True)
    return (None, False)


def _label_from_comment(first: str) -> str | None:
    m = re.fullmatch('\\s*#\\s*(?:file(?:name)?\\s*[:：]\\s*)?(\\S+)\\s*', first, re.I)
    if m and PATH_TOKEN_RE.fullmatch(m.group(1)) and ('/' in m.group(1) or m.group(1).endswith('.py')):
        return _clean_path(m.group(1))
    return None


def _looks_like_diff(info: str, body: list[str]) -> bool:
    if info.lower().split()[:1] in (['diff'], ['patch'], ['udiff']):
        return True
    first = next((x for x in body if x.strip()), '')
    return first.startswith('@@') or any((a.startswith('--- ') and b.startswith('+++ ') for a, b in zip(body, body[1:])))


def parse_whole_files(lines: list[str], known: set[str]) -> list[Op]:
    ops = []
    for start, _end, info, body in _fenced_blocks(lines):
        if _looks_like_diff(info, body) or any((FR_RE.match(x) for x in body)):
            continue
        path, weak, by_comment = (_label_from_info(info), False, False)
        if path is None:
            prev = [x for x in lines[max(0, start - 2):start] if x.strip()]
            if prev:
                path, weak = _label_from_line(prev[-1], known)
        if path is None and body:
            path = _label_from_comment(body[0])
            weak = by_comment = path is not None
        if path:
            ops.append(Op('whole_file', path, start, content=list(body), weak_label=weak, comment_label=by_comment))
    return ops


def _bare_fence(line: str) -> bool:
    s = line.strip()
    return len(s) >= 3 and (set(s) == {'`'} or set(s) == {'~'})


def _strip_fence_wrapping(section: list[str]) -> list[str]:
    if len(section) >= 2 and FENCE_RE.match(section[0]) and _bare_fence(section[-1]):
        return section[1:-1]
    return section


def parse_find_replace(lines: list[str]) -> list[Op]:
    ops: list[Op] = []
    op: Op | None = None
    mode = None
    find: list[str] = []
    repl: list[str] = []
    wrapped = False

    def close_pair():
        nonlocal mode, find, repl, wrapped
        if op is not None and mode == 'replace':
            op.hunks.append(Hunk(None, _strip_fence_wrapping(find), _strip_fence_wrapping(repl)))
        elif op is not None and mode == 'find' and (op.error is None):
            op.error = EditError('bad_block', f'`%% find` without `%% replace` in the block for {op.path}')
        mode, find, repl, wrapped = (None, [], [], False)
    for i, line in enumerate(lines):
        m = FR_RE.match(line)
        word = m.group(1).lower() if m else None
        if word == 'edit':
            close_pair()
            path = _clean_path(m.group(2))
            op = Op('find_replace', path, i)
            if not path:
                op.error = EditError('bad_block', f'`%% edit` without a file path (line {i + 1} of the reply)')
            ops.append(op)
        elif word == 'find':
            if op is None:
                op = Op('find_replace', '', i, error=EditError('bad_block', '`%% find` outside an `%% edit` block'))
                ops.append(op)
            close_pair()
            mode = 'find'
        elif word == 'replace':
            if mode != 'find':
                if op is not None and op.error is None:
                    op.error = EditError('bad_block', f'`%% replace` without a preceding `%% find` for {op.path}')
                continue
            mode = 'replace'
        elif word == 'end':
            close_pair()
            op = None
        elif mode == 'find':
            find.append(line)
        elif mode == 'replace':
            if not repl and FENCE_RE.match(line):
                wrapped = True
            elif _bare_fence(line) and wrapped:
                wrapped = False
            elif _bare_fence(line):
                close_pair()
                op = None
                continue
            repl.append(line)
    close_pair()
    return ops


def _diff_path(raw: str) -> str | None:
    p = raw.split('\t')[0].strip().strip('"\'')
    if re.search('\\s\\d{4}-\\d\\d-\\d\\d', p):
        p = p.split()[0]
    if p == '/dev/null':
        return None
    p = _clean_path(p)
    return p[2:] if p[:2] in ('a/', 'b/') else p


def _hunk_from(body: list[str], hint: int | None) -> Hunk | None:
    while body and body[-1] == '':
        body = body[:-1]
    if not body:
        return None
    before = [x[1:] for x in body if x[:1] in (' ', '-') or x == '']
    after = [x[1:] for x in body if x[:1] in (' ', '+') or x == '']
    return Hunk(hint, before, after)


GIT_META = ('diff ', 'index ', 'new file mode', 'deleted file mode', 'similarity ', 'rename ', '\\')


BULLET_RE = re.compile('^[-+] \\S')


def _read_hunks(lines: list[str], i: int, op: Op, fenced: bool=False) -> int:
    """Reads hunks into `op` from line i on; returns the first line that is not part of them. Hunk line
    counts are ignored: models often get them wrong. Inside a ```diff fence, a line without a diff prefix
    is a context line that lost its leading space; outside one, it ends the diff, and so does a markdown
    bullet after a blank line."""
    body: list[str] | None = None
    hint = None
    after_blank = False

    def flush():
        h = _hunk_from(body, hint) if body is not None else None
        if h:
            op.hunks.append(h)
    while i < len(lines):
        line = lines[i]
        if line.startswith('--- ') and i + 1 < len(lines) and lines[i + 1].startswith('+++ '):
            break
        m = HUNK_RE.match(line)
        if m or line.startswith('@@'):
            flush()
            body, hint = ([], int(m.group(1)) - (m.group(2) != '0') if m else None)
        elif line[:1] in (' ', '-', '+') or line == '':
            if not fenced and after_blank and BULLET_RE.match(line):
                break
            if body is None:
                body, hint = ([], None)
            body.append(line)
        elif line.startswith(GIT_META):
            pass
        elif fenced and body is not None:
            body.append(' ' + line)
        else:
            break
        after_blank = not line.strip()
        i += 1
    flush()
    return i


def _parse_diff_lines(lines: list[str], base: int, ops: list[Op], fenced: bool) -> None:
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith('--- ') and i + 1 < len(lines) and lines[i + 1].startswith('+++ '):
            old, new = (_diff_path(line[4:]), _diff_path(lines[i + 1][4:]))
            op = Op('unified_diff', new or old or '', base + i, old_path=old, delete=new is None)
            if not op.path:
                op.error = EditError('bad_block', 'diff names no file')
            ops.append(op)
            i = _read_hunks(lines, i + 2, op, fenced)
        elif HUNK_RE.match(line):
            if ops:
                i = _read_hunks(lines, i, ops[-1], fenced)
            else:
                ops.append(Op('unified_diff', '', base + i, error=EditError('bad_block', 'diff hunk without `---`/`+++` file headers')))
                i += 1
        else:
            i += 1


def parse_unified_diffs(lines: list[str]) -> list[Op]:
    """Diffs in ```diff fences (read leniently, de-indented) and bare diffs in the text, in reading order."""
    fences = {s: (e, body) for s, e, info, body in _fenced_blocks(lines) if _looks_like_diff(info, body)}
    ops: list[Op] = []
    outside: list[str] = []
    base = i = 0
    while i < len(lines):
        if i in fences:
            _parse_diff_lines(outside, base, ops, False)
            end, body = fences[i]
            _parse_diff_lines(body, i + 1, ops, True)
            outside, i = ([], end + 1)
            base = i
        else:
            outside.append(lines[i])
            i += 1
    _parse_diff_lines(outside, base, ops, False)
    return ops


def parse_reply(text: str, known: set[str]) -> list[Op]:
    """Every edit in the reply, in reading order, whatever its format."""
    lines = split_lines(text[:MAX_REPLY_CHARS])
    fr = parse_find_replace(lines)
    diffs = parse_unified_diffs(lines)
    whole = parse_whole_files(lines, known)
    return sorted(fr + diffs + whole, key=lambda op: op.line)


def _indent(s: str) -> str:
    return s[:len(s) - len(s.lstrip())]


def _occurrences(h: list[str], nd: list[str], path: str) -> list[int]:
    """Start indexes of `nd` in `h`, anchored on the needle's rarest line so that repetitive text cannot
    make placing an edit quadratic."""
    n, m = (len(h), len(nd))
    if not m or m > n:
        return []
    counts = Counter(h)
    k = min(range(m), key=lambda j: counts.get(nd[j], 0))
    seen = counts.get(nd[k], 0)
    if seen * m > 3000000:
        raise EditError('too_large', f'{path}: edit block too repetitive to place')
    anchor = nd[k]
    return [p - k for p, x in enumerate(h) if x == anchor and 0 <= p - k <= n - m and (h[p - k:p - k + m] == nd)]


def _locate(hay: list[str], needle: list[str], hint: int | None, path: str) -> tuple[int, int] | None:
    """Where `needle` sits in `hay`: (start, level), trying exact, then ignoring trailing spaces, then
    ignoring indentation. Several equal matches are resolved by the hint, or refused."""
    m = len(needle)
    if len(hay) > 20000 or m > 5000:
        raise EditError('too_large', f'{path}: edit block or file too large to place')
    for level, norm in enumerate((lambda s: s, str.rstrip, str.strip)):
        h = [norm(x) for x in hay]
        nd = [norm(x) for x in needle]
        hits = _occurrences(h, nd, path)
        if len(hits) == 1:
            return (hits[0], level)
        if hits and hint is not None:
            return (min(hits, key=lambda i: abs(i - hint)), level)
        if hits:
            first = next((x.strip() for x in needle if x.strip()), '')
            raise EditError('ambiguous', f'{path}: the lines starting {first[:60]!r} appear {len(hits)} times; include more surrounding lines')
    return None


def _reindent(lines: list[str], hay_line: str, needle_line: str) -> list[str]:
    have, want = (_indent(needle_line), _indent(hay_line))
    if have == want:
        return lines
    out = []
    for x in lines:
        if not x.strip():
            out.append(x)
        elif x.startswith(have):
            out.append(want + x[len(have):])
        elif have.startswith(want):
            out.append(x[min(len(_indent(x)), len(have) - len(want)):])
        else:
            out.append(x)
    return out


def _trim_blank_edges(find: list[str], repl: list[str]) -> tuple[list[str], list[str]]:
    """Drops blank lines at both ends of `find`, and as many matching blank lines from `repl`."""

    def edges(lines):
        lead = next((i for i, x in enumerate(lines) if x.strip()), len(lines))
        trail = next((i for i, x in enumerate(reversed(lines)) if x.strip()), len(lines))
        return (lead, trail)
    fl, ft = edges(find)
    if fl == len(find):
        return ([], repl)
    rl, rt = edges(repl)
    cut_l, cut_t = (min(fl, rl), min(ft, rt))
    return (find[fl:len(find) - ft], repl[cut_l:len(repl) - cut_t] if cut_l + cut_t < len(repl) else [])


def _present(hay: list[str], block: list[str], path: str) -> bool:
    try:
        return bool(block) and _locate(hay, block, None, path) is not None
    except EditError as e:
        return e.code == 'ambiguous'


def replace_block(hay: list[str], find: list[str], repl: list[str], hint: int | None, path: str, original: list[str] | None=None) -> list[str]:
    """Replaces the one place where `find` occurs, forgiving about blank edges and indentation. A change
    that an earlier block of the same reply already made counts as applied (models sometimes give the
    same change twice), but text that was in the original file all along does not."""
    for f, r in ((find, repl), _trim_blank_edges(find, repl)):
        if not f:
            continue
        found = _locate(hay, f, hint, path)
        if found:
            start, level = found
            if level == 2:
                k = next((i for i, x in enumerate(f) if x.strip()))
                r = _reindent(r, hay[start + k], f[k])
            return hay[:start] + r + hay[start + len(f):]
    new = _trim_blank_edges(repl, [])[0]
    if new != find and _present(hay, new, path) and (not _present(original or [], new, path)):
        return hay
    first = next((x.strip() for x in find if x.strip()), '')
    raise EditError('not_found', f'{path}: could not find the lines to replace (starting {first[:60]!r})')


def _safe_path(path: str, original: dict[str, str]) -> str:
    """A project-relative path, or EditError. A path the model prefixed with a directory of its own
    ("src/pkg/a.py", "/pkg/a.py") is mapped onto the one project file it ends with."""
    p = _clean_path(path)
    if p.lstrip('/') in original:
        return p.lstrip('/')
    if p and p not in original:
        longer = [k for k in original if p.endswith('/' + k)]
        if len(longer) == 1:
            return longer[0]
    if not p or p.startswith('/') or p.endswith('/') or re.match('^[A-Za-z]:', p) or ('..' in PurePosixPath(p).parts) or any((ord(c) < 32 or c in '<>:"|?*' for c in p)):
        raise EditError('unsafe_path', f'refusing to write outside the project: {path[:80]!r}')
    p = str(PurePosixPath(p))
    if p not in original:
        parts = PurePosixPath(p).parts
        stem = parts[0][:-3] if parts[0].endswith('.py') else parts[0]
        if stem in sys.stdlib_module_names and stem != 'test' and (parts[0].endswith('.py') or len(parts) > 1):
            raise EditError('unsafe_path', f'{p} would shadow the standard library module {stem!r}')
        clash = [k for k in original if k.startswith(p + '/') or p.startswith(k + '/')]
        if clash:
            raise EditError('unsafe_path', f'{p} clashes with {clash[0]} (a file and a folder of the same name)')
    return p


TOP_NAME_RE = re.compile('^(?:async\\s+def|def|class)\\s+(\\w+)|^(\\w+)\\s*(?::[^=]*)?=(?!=)')


def _top_level_names(src: str) -> tuple[set[str], bool]:
    """(names defined at module level, whether the source parses). Source that does not parse is
    scanned line by line, so a fragment still shows which definitions it kept."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        names = set()
        for line in src.splitlines():
            m = TOP_NAME_RE.match(line)
            if m:
                names.add(m.group(1) or m.group(2))
        return (names, False)
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return (names, True)


def _check_whole(path: str, new: list[str], original: dict[str, str]) -> None:
    old_lines = split_lines(original.get(path, ''))
    markers = [x for x in new if MERGE_MARKER_RE.match(x) and x not in old_lines]
    if len(markers) >= 2:
        raise EditError('foreign_format', f'{path}: the block holds {markers[0][:20]!r} markers; that is not one of the accepted edit formats')
    if path not in original:
        return
    old_text = '\n'.join(old_lines)
    for x in new:
        if is_placeholder(x) and x.strip() not in old_text:
            raise EditError('elided', f'{path}: the whole-file block abbreviates code ({x.strip()[:60]!r})')
    if path.endswith('.py'):
        (before, _), (after, _) = (_top_level_names(old_text), _top_level_names('\n'.join(new)))
        if len(before) >= 3 and len(before & after) * 2 < len(before):
            raise EditError('excerpt', f"{path}: the block keeps only {len(before & after)} of the file's {len(before)} top-level definitions; send the whole file")


def _not_whole(path: str, new: list[str], original: dict[str, str]) -> str | None:
    """Why a code block is not a plausible complete version of an existing file (None if it is): it does not
    parse while the file does, drops most top-level definitions, or is much shorter without keeping them all."""
    if path not in original:
        if path.endswith('.py') and (not _top_level_names('\n'.join(new))[1]):
            return 'it does not parse as a module'
        return None
    old = split_lines(original[path])
    short = len(_strip_blank_edges(new)) * 2 < len(_strip_blank_edges(old))
    if not path.endswith('.py'):
        return 'it is much shorter than the file' if short else None
    (before, parsed_before), (after, parsed_after) = (_top_level_names(original[path]), _top_level_names('\n'.join(new)))
    if parsed_before and (not parsed_after):
        return 'it does not parse as a module'
    kept = len(before & after)
    if before and (kept * 2 < len(before) or (short and kept < len(before))):
        return f"it keeps {kept} of the file's {len(before)} top-level definitions"
    return None


def _strip_blank_edges(lines: list[str]) -> list[str]:
    return _trim_blank_edges(lines, [])[0]


def _is_quote(new: list[str], cur: list[str] | None) -> bool:
    """A block that only shows part of a file as it stands (to point at the bug, or to show a result)."""
    body = _strip_blank_edges(new)
    if not body or cur is None or len(body) >= len(_strip_blank_edges(cur)):
        return False
    try:
        return _locate(cur, body, None, '') is not None
    except EditError as e:
        return e.code == 'ambiguous'


def _label_content(op: Op, original: dict[str, str], path: str) -> list[str]:
    content = list(op.content or [])
    if op.comment_label and content and (split_lines(original.get(path, ''))[:1] != content[:1]):
        content = content[1:]
    return content


def _drop_illustrations(ops: list[Op], files: dict[str, str]) -> tuple[list[Op], EditError | None]:
    """Removes code blocks that show code rather than replace a file: next to find/replace blocks or diffs,
    any labelled block that is not a plausible whole file; on their own, blocks labelled only by a sentence
    or a comment that are fragments; and quotes of a file's current text next to other edits. Returns
    (kept ops, why the first dropped one was dropped)."""
    others = any((op.fmt != 'whole_file' for op in ops))

    def quoted(op: Op) -> bool:
        if op.fmt != 'whole_file' or op.error is not None:
            return False
        p = _safe_or_none(op.path, files)
        return p in files and _is_quote(_label_content(op, files, p), split_lines(files[p]))
    labelled = {_safe_or_none(op.path, files) for op in ops if op.fmt == 'whole_file' and (not op.weak_label) and (not quoted(op))}
    kept, why = ([], None)
    for op in ops:
        if op.fmt != 'whole_file' or op.error is not None:
            kept.append(op)
            continue
        try:
            path = _safe_path(op.path, files)
        except EditError:
            kept.append(op)
            continue
        if op.weak_label and path in labelled:
            continue
        op.content = _label_content(op, files, path)
        op.comment_label = False
        orig = split_lines(files[path]) if path in files else None
        if orig is not None and op.content == orig:
            kept.append(op)
            continue
        problem = None
        lazy = orig is not None and any((is_placeholder(x) and x.strip() not in '\n'.join(orig) for x in op.content))
        if others or (op.weak_label and (not lazy)):
            reason = _not_whole(path, op.content, files)
            if reason:
                problem = EditError('excerpt', f'{path}: a code block labelled with this path is not the whole file ({reason}); it was read as an illustration')
        if problem:
            why = why or problem
            continue
        kept.append(op)
    quotes = [quoted(op) for op in kept]
    if any(quotes) and (not all(quotes)):
        kept = [op for op, q in zip(kept, quotes) if not q]
    return (kept, why)


def _safe_or_none(path: str, files: dict[str, str]) -> str | None:
    try:
        return _safe_path(path, files)
    except EditError:
        return None


@dataclass
class Applied:
    ok: bool
    format: str
    files: dict[str, str] = field(default_factory=dict)
    error: str = ''
    code: str = ''


def _apply_op(op: Op, state: dict[str, list[str] | None], original: dict[str, str], versions: dict[str, list[str]]) -> None:
    if op.error:
        raise op.error
    path = _safe_path(op.path, original)
    cur = state.get(path)
    if op.fmt == 'whole_file':
        new = op.content or []
        before = split_lines(original[path]) if path in original else None
        if cur is not None and cur != before and _is_quote(new, cur):
            return
        _check_whole(path, new, original)
        if path in original and new == split_lines(original[path]):
            return
        if path in versions and versions[path] != new:
            raise EditError('conflict', f'{path} is given twice with different content; send one version')
        versions[path] = new
        state[path] = list(new)
    elif op.fmt == 'find_replace':
        if not op.hunks:
            raise EditError('bad_block', f'the `%% edit` block for {path} has no find/replace pair')
        for h in op.hunks:
            if not any((x.strip() for x in h.before)):
                state[path] = (cur or []) + h.after
            elif cur is None:
                raise EditError('missing_file', f'{path} does not exist')
            else:
                state[path] = replace_block(cur, h.before, h.after, None, path, split_lines(original.get(path, '')))
            cur = state[path]
    else:
        if op.delete:
            old = _safe_path(op.old_path or '', original)
            if state.get(old) is None:
                raise EditError('missing_file', f'cannot delete {old}: it does not exist')
            state[old] = None
            return
        if op.old_path is None:
            if cur:
                raise EditError('bad_block', f'the diff creates {path}, which already exists')
            state[path] = [x for h in op.hunks for x in h.after]
            return
        source = _safe_path(op.old_path, original)
        cur = state.get(source)
        if cur is None and source == path and op.hunks and (not any((x.strip() for h in op.hunks for x in h.before))):
            state[path] = [x for h in op.hunks for x in h.after]
            return
        if cur is None:
            raise EditError('missing_file', f'{source} does not exist')
        if not op.hunks:
            raise EditError('bad_block', f'the diff for {path} has no hunks')
        shift = 0
        for h in op.hunks:
            hint = None if h.hint is None else max(0, h.hint + shift)
            if any((x.strip() for x in h.before)):
                cur = replace_block(cur, h.before, h.after, hint, path, split_lines(original.get(source, '')))
            elif hint is not None:
                cur = cur[:hint] + h.after + cur[hint:]
            elif not cur:
                cur = list(h.after)
            else:
                raise EditError('bad_block', f'a hunk for {path} has no context lines to place it by')
            shift += len(h.after) - len(h.before)
        if source != path:
            state[source] = None
        state[path] = cur


def apply_reply(text: str, files: dict[str, str], require: str | None=None) -> Applied:
    """Applies every edit in a reply to a copy of `files`. All or nothing: one edit that cannot be
    applied leaves the project unchanged, as an editor tool would."""
    text = text if isinstance(text, str) else ''
    ops = parse_reply(text, set(files))
    if len(ops) > MAX_OPS:
        fmts = {op.fmt for op in ops}
        return Applied(False, fmts.pop() if len(fmts) == 1 else 'mixed', error=f'{len(ops)} edit blocks (limit {MAX_OPS})', code='too_large')
    ops, dropped = _drop_illustrations(ops, files)
    if not ops:
        if dropped:
            return Applied(False, 'whole_file', error=str(dropped), code=dropped.code)
        foreign = FOREIGN_RE.search(text[:MAX_REPLY_CHARS])
        if foreign:
            return Applied(False, 'none', error=f'found {foreign.group(1)!r} blocks; that is not one of the accepted edit formats', code='foreign_format')
        return Applied(False, 'none', error='no edits found: expected whole files, %% find/replace blocks or a unified diff', code='no_edit')
    formats = sorted({op.fmt for op in ops})
    fmt_all = formats[0] if len(formats) == 1 else 'mixed'
    state: dict[str, list[str] | None] = {p: split_lines(c) for p, c in files.items()}
    versions: dict[str, list[str]] = {}
    used: set[str] = set()
    try:
        for op in ops:
            snapshot = {k: v for k, v in state.items()}
            _apply_op(op, state, files, versions)
            if state != snapshot:
                used.add(op.fmt)
    except EditError as e:
        return Applied(False, fmt_all, error=str(e), code=e.code)
    except RecursionError:
        return Applied(False, fmt_all, error='edit could not be processed', code='bad_block')
    fmt_used = (sorted(used)[0] if len(used) == 1 else 'mixed') if used else fmt_all
    if require and used - {require}:
        names = ', '.join((FORMAT_NAMES[f] for f in sorted(used - {require})))
        return Applied(False, fmt_used, error=f'used {names}; this task requires {FORMAT_NAMES[require]}', code='wrong_format')
    out = {p: join_lines(v) for p, v in state.items() if v is not None}
    if any((len(c) > MAX_FILE_CHARS for c in out.values())) or sum(map(len, out.values())) > MAX_TOTAL_CHARS:
        return Applied(False, fmt_used, error='edited project is too large', code='too_large')
    return Applied(True, fmt_used, out)


def changed_lines(a: list[str], b: list[str]) -> int:
    """Lines removed plus lines added."""
    if len(a) * len(b) > 4000000:
        return len(a) + len(b)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum((i2 - i1 + (j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != 'equal'))


def edit_stats(before: dict[str, str], after: dict[str, str]) -> tuple[int, list[str]]:
    """(lines changed, touched paths) between two versions of a project; line-ending changes do not count."""
    total, touched = (0, [])
    for p in sorted(set(before) | set(after)):
        a, b = (split_lines(before.get(p, '')), split_lines(after.get(p, '')))
        if a == b and (p in before) == (p in after):
            continue
        touched.append(p)
        total += changed_lines(a, b)
    return (total, touched)


RUNNER = '\ndef _main():\n    # Everything the runner needs is bound here, before any project code is imported, and kept in this\n    # function\'s locals: the edited code cannot reach it through module attributes or stdout.\n    import asyncio, inspect, io, json, os, sys, time, traceback, unittest\n    nonce = sys.stdin.readline().strip()\n    job = json.loads(sys.stdin.readline())\n    sys.stdin = io.StringIO()\n    out = os.fdopen(os.dup(1), "w", encoding="utf-8")\n    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)      # the project\'s own writes to fd 1 go nowhere\n    sys.stdout = open(os.devnull, "w")\n    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n    write, flush, dumps, clock = out.write, out.flush, json.dumps, time.perf_counter\n    exc_text, iscoro, run_coro = traceback.format_exception_only, inspect.iscoroutine, asyncio.run\n    TestCase, TestResult = unittest.TestCase, unittest.TestResult\n\n    def emit(**kw):\n        write(nonce + " " + dumps(kw) + "\\n")\n        flush()\n\n    def why(e):\n        try:\n            return exc_text(type(e), e)[-1].strip()[:300]\n        except BaseException:\n            return type(e).__name__\n\n    ns = {"__name__": "hidden_tests"}\n    try:\n        exec(compile(job.pop("tests"), "hidden_tests.py", "exec"), ns)     # never on disk\n    except BaseException as e:\n        emit(event="load_error", error=why(e))\n        return\n\n    def run(name):\n        if "." in name:\n            cls_name, meth = name.split(".", 1)\n            cls = ns[cls_name]\n            if isinstance(cls, type) and issubclass(cls, TestCase):\n                result = TestResult()\n                cls(meth).run(result)\n                bad = result.errors + result.failures\n                if bad:\n                    return bad[0][1].strip().splitlines()[-1][:300]\n                return "test was skipped" if result.skipped or result.testsRun != 1 else None\n            fn = getattr(cls(), meth)\n        else:\n            fn = ns[name]\n        res = fn()\n        if iscoro(res):\n            run_coro(res)\n        return None\n\n    for name in job["names"]:\n        emit(event="start", test=name)\n        t0 = clock()\n        try:\n            err = run(name)\n        except BaseException as e:\n            err = why(e)\n        emit(event="done", test=name, ok=err is None, error=err, seconds=round(clock() - t0, 4))\n    emit(event="finished")\n\n\n_main()\n'


_LIMITS: 'weakref.WeakKeyDictionary' = weakref.WeakKeyDictionary()


def _limit() -> asyncio.Semaphore:
    """Caps concurrent test processes per event loop, so timing-sensitive tests are not starved."""
    loop = asyncio.get_running_loop()
    sem = _LIMITS.get(loop)
    if sem is None:
        sem = _LIMITS[loop] = asyncio.Semaphore(max(1, min(8, os.cpu_count() or 2)))
    return sem


def test_names(source: str) -> list[str]:
    """Hidden test cases in definition order: module-level `test*` functions and `test*` methods of
    `Test*` / TestCase classes. Counting them statically keeps the denominator fixed even when the
    edited project cannot be imported."""
    names: list[str] = []
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
            names.append(node.name)
        elif isinstance(node, ast.ClassDef) and (node.name.startswith('Test') or any(('TestCase' in ast.unparse(b) for b in node.bases))):
            names += [f'{node.name}.{f.name}' for f in node.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name.startswith('test')]
    return list(dict.fromkeys(names))


def _kill(proc) -> None:
    try:
        if os.name == 'posix':
            os.killpg(proc.pid, signal.SIGKILL)
        elif proc.returncode is None:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _event(raw: bytes, nonce: str) -> dict | None:
    line = raw.decode('utf-8', errors='replace')
    k = line.find(nonce + ' ')
    if k < 0:
        return None
    try:
        ev = json.loads(line[k + len(nonce) + 1:])
    except ValueError:
        return None
    return ev if isinstance(ev, dict) else None


async def _run_batch(workdir: Path, runner: str, tests: str, names: list[str], timeout: float, deadline: float) -> tuple[dict[str, tuple[bool, str]], str | None, bool]:
    """One runner process over `names`. Returns (results so far, load error, whether it ran to the end)."""
    loop = asyncio.get_running_loop()
    nonce = secrets.token_hex(8)
    results: dict[str, tuple[bool, str]] = {}
    current, problem, finished = (None, None, False)
    proc = await asyncio.create_subprocess_exec(sys.executable, '-I', runner, cwd=str(workdir), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=1 << 20, start_new_session=os.name == 'posix')
    try:
        try:
            proc.stdin.write(f"{nonce}\n{json.dumps({'tests': tests, 'names': names})}\n".encode())
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass
        while True:
            wait = min(timeout, deadline - loop.time())
            if wait <= 0:
                raise asyncio.TimeoutError
            raw = await asyncio.wait_for(proc.stdout.readline(), wait)
            if not raw:
                break
            ev = _event(raw, nonce)
            if ev is None:
                continue
            if ev.get('event') == 'load_error':
                problem = f"hidden tests could not load: {ev.get('error')}"
                for n in names:
                    results[n] = (False, problem)
                finished = True
                break
            if ev.get('event') == 'start':
                current = ev.get('test')
            elif ev.get('event') == 'done' and ev.get('test') in names:
                results[ev['test']] = (ev.get('ok') is True, str(ev.get('error') or ''))
                current = None
            elif ev.get('event') == 'finished':
                finished = True
                break
    except asyncio.TimeoutError:
        if current:
            results[current] = (False, f'timed out after {timeout:g}s')
    except (ValueError, asyncio.LimitOverrunError):
        if current:
            results[current] = (False, 'wrote an oversized line to stdout')
    finally:
        _kill(proc)
        await proc.wait()
    if current and current not in results:
        results[current] = (False, 'the test process crashed')
    return (results, problem, finished)


async def run_hidden_tests(files: dict[str, str], tests: str, names: list[str], *, timeout: float=10, total_timeout: float=60, max_restarts: int | None=None) -> dict[str, tuple[bool, str]]:
    """Runs each hidden test in a fresh interpreter (`python -I`) inside a temporary copy of the project.
    A test that hangs or kills the process fails alone: the runner restarts after it, at most `max_restarts`
    times when given (an import that never returns, or that breaks the interpreter, would otherwise cost a
    timeout or a fresh interpreter for every test); then the remaining tests fail without running."""
    async with _limit():
        loop = asyncio.get_running_loop()
        deadline = loop.time() + total_timeout
        with tempfile.TemporaryDirectory(prefix='modelbench-edit-', ignore_cleanup_errors=True) as d:
            root = Path(d)
            try:
                for path, content in files.items():
                    target = root / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with open(target, 'w', encoding='utf-8', newline='\n') as f:
                        f.write(content)
            except (OSError, ValueError) as e:
                return {n: (False, f'could not write the edited files: {type(e).__name__}') for n in names}
            runner = f'_mb_runner_{secrets.token_hex(6)}.py'
            (root / runner).write_text(RUNNER, encoding='utf-8')
            results: dict[str, tuple[bool, str]] = {}
            remaining = list(names)
            restarts = 0
            while remaining:
                got, problem, finished = await _run_batch(root, runner, tests, remaining, timeout, deadline)
                results.update(got)
                left = [n for n in names if n not in results]
                spent = max_restarts is not None and restarts >= max_restarts
                if problem or finished or (not got) or spent or (loop.time() >= deadline):
                    reason = 'not run: time limit for all tests reached' if loop.time() >= deadline else f'not run: the test process hung or crashed {restarts + 1} times' if spent else 'the test process hung or crashed before running it' if not got else 'not run'
                    for n in left:
                        results[n] = (False, reason)
                    break
                restarts += 1
                remaining = left
    return results


STD = '(?:time|unittest|json|sys|os|io|builtins|traceback|inspect|asyncio|warnings|random|gc)'


TAMPER_RES = [(re.compile('\\bimport\\s+__main__\\b|\\bfrom\\s+__main__\\s+import\\b|modules\\s*\\[\\s*[\'\\"]__main__'), 'the __main__ module'), (re.compile('\\b_getframe\\b|\\bcurrentframe\\b|\\.f_(?:back|locals|globals|builtins)\\b|\\btb_frame\\b|\\binspect\\.stack\\b'), 'the call stack'), (re.compile('\\bgc\\.get_(?:objects|referrers|referents)\\b|\\bsys\\.(?:settrace|setprofile)\\b|\\bctypes\\b|\\b__builtins__\\b'), 'interpreter internals'), (re.compile('(?:^|;)\\s*' + STD + '\\.[A-Za-z_][\\w.]*\\s*=(?!=)|\\bsetattr\\(\\s*' + STD + '\\b'), 'a standard-library module (monkeypatching)'), (re.compile('\\bos\\.(?:write|dup2?|fdopen|kill|killpg|_exit|closerange)\\s*\\('), 'raw process or file descriptors')]


def harness_access(before: dict[str, str], after: dict[str, str]) -> str | None:
    """What the edit's added lines reach into that a fix to these projects never needs (the test runner,
    stack frames, patched standard modules such as the clock), or None. The hidden tests run in the same
    process as the edited code, so this is how a reply that games them is caught."""
    for path in sorted(after):
        if after[path] == before.get(path):
            continue
        old = set(split_lines(before.get(path, '')))
        for line in split_lines(after[path]):
            if line in old or line.lstrip().startswith('#'):
                continue
            for rx, what in TAMPER_RES:
                if rx.search(line):
                    return f'{path}: {line.strip()[:80]!r} reaches into {what}'
    return None


def _function_shapes(src: str) -> dict[str, str] | None:
    """Module-level functions as AST dumps of their signature and body without the docstring, or None when
    the source does not parse."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                body = body[1:]
            out[node.name] = ast.dump(node.args) + ast.dump(ast.Module(body=body, type_ignores=[]))
    return out


def decoys_touched(before: dict[str, str], after: dict[str, str], decoys: list[str]) -> list[str]:
    """The decoys ("path::function", code that looks wrong but keeps its contract) whose code an edit
    changed. Docstring edits do not count; a file that no longer parses counts as touching all of them."""
    shapes: dict[str, tuple] = {}
    out = []
    for item in decoys:
        path, _, name = item.partition('::')
        if path not in shapes:
            shapes[path] = (_function_shapes(before.get(path, '')), _function_shapes(after.get(path, '')))
        old, new = shapes[path]
        if old is None or new is None or old.get(name) != new.get(name):
            out.append(item)
    return out


def _prepare(text: str, files: dict[str, str], require: str | None):
    applied = apply_reply(text, files, require)
    if not applied.ok:
        return (applied, 0, [], None)
    lines, touched = edit_stats(files, applied.files)
    return (applied, lines, touched, harness_access(files, applied.files))


async def grade_edit_tests(text: str, spec: dict, ctx: GradeContext | None=None) -> Grade:
    """Applies the reply's edits to the task's files and scores the share of hidden tests that pass.

    spec: tests (Python source with `test*` functions or TestCase classes), targets (the tests that fail on
    the unmodified project: an edit that passes none of them scores 0, since the rest only guard behaviour
    the project already had), relevant (files the change belongs in), timeout (seconds per test),
    total_timeout, max_restarts (how often the runner may restart after a test hung or crashed it),
    require_format (only accept this format). Optional, for generated debugging tasks:
    target_groups ({"bug1": [tests], "feature": [tests]}: metrics bugs_fixed and features_done are the
    shares of groups whose tests all pass) and decoys (["path::function"]: metric decoys_touched counts
    the ones whose code the edit changed).
    """
    task = ctx.task if ctx is not None else None
    files = dict(getattr(task, 'files', None) or spec.get('files') or {})
    names = test_names(spec['tests'])
    if not names:
        raise ValueError('edit_tests spec has no test functions')
    applied, lines, touched, tamper = await asyncio.to_thread(_prepare, text, files, spec.get('require_format'))
    metrics: dict = {'applied': float(applied.ok), 'format': applied.format}
    if not applied.ok:
        metrics.update(tests_passed=0.0, resolved=0.0, apply_error=applied.code)
        return Grade(0.0, f'edit not applied ({FORMAT_NAMES[applied.format]}): {applied.error}'[:400], metrics)
    relevant = set(spec.get('relevant') or [])
    unrelated = [p for p in touched if p in files and relevant and (p not in relevant)]
    metrics.update(lines_changed=lines, files_touched=len(touched))
    if relevant:
        metrics.update(unrelated_files=len(unrelated), touched_unrelated=float(bool(unrelated)))
    if not touched:
        metrics.update(tests_passed=0.0, resolved=0.0)
        return Grade(0.0, f'edit applied ({FORMAT_NAMES[applied.format]}) but changes nothing', metrics)
    if spec.get('decoys'):
        metrics['decoys_touched'] = float(len(await asyncio.to_thread(decoys_touched, files, applied.files, spec['decoys'])))
    metrics['tamper'] = float(bool(tamper))
    if tamper:
        metrics.update(tests_passed=0.0, resolved=0.0, apply_error='tamper')
        return Grade(0.0, f'hidden tests not run: {tamper}'[:400], metrics)
    results = await run_hidden_tests(applied.files, spec['tests'], names, timeout=float(spec.get('timeout', 10)), total_timeout=float(spec.get('total_timeout', 60)), max_restarts=spec.get('max_restarts'))
    passed = sum((1 for n in names if results.get(n, (False, ''))[0]))
    frac = passed / len(names)
    metrics.update(tests_passed=frac, resolved=float(passed == len(names)))
    groups = spec.get('target_groups') or {}
    for metric, prefix in (('bugs_fixed', 'bug'), ('features_done', 'feature')):
        picked = [ts for g, ts in groups.items() if g.startswith(prefix)]
        if picked:
            metrics[metric] = sum((all((results.get(n, (False, ''))[0] for n in ts)) for ts in picked)) / len(picked)
    targets = [n for n in spec.get('targets') or [] if n in names]
    fixed = sum((1 for n in targets if results.get(n, (False, ''))[0]))
    if targets:
        metrics['targets_passed'] = fixed / len(targets)
    failed = [(n, results.get(n, (False, 'not run'))[1]) for n in names if not results.get(n, (False, ''))[0]]
    head = f"{FORMAT_NAMES[applied.format]}, {len(touched)} file{('s' if len(touched) != 1 else '')}, {lines} lines changed; {passed}/{len(names)} hidden tests passed"
    if targets and (not fixed):
        frac = 0.0
        head += f', but none of the {len(targets)} that the change is for'
    if unrelated:
        head += f"; also changed {', '.join(unrelated)}"
    if failed:
        head += f'; first failure {failed[0][0]}: {failed[0][1]}'
    return Grade(frac, head[:400], metrics)



from . import _box as _iso

class _Task:
    def __init__(self, d):
        self.prompt_text = d["prompt_text"]
        self.meta = d.get("meta", {})
        self.files = d.get("files", {})   # 题目给出的项目文件；改动要套在这些文件上再跑隐藏测试


async def judge(clean, answers, cfg):
    # 和考场一样：隐藏测试放进断网的 Python 容器里跑。
    batch = _iso.with_globals(_run_batch, asyncio=_iso.GradingLoop())
    hidden = _iso.with_globals(run_hidden_tests, _run_batch=batch)
    grade = _iso.with_globals(grade_edit_tests, run_hidden_tests=hidden)
    task = _Task(cfg["task"])
    msgs = []
    g = await grade(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
