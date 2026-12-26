# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json
from dataclasses import field
from dataclasses import dataclass
from typing import Any
import re
from . import content as C


SCAN_CHARS = 120000


KEY_HITS = 4


DECODE_TRIES = 16


def answer_json(text: str, key: str) -> dict | None:
    """The JSON object, fenced or bare, that the last occurrence of `key` belongs to (a final answer after a
    draft wins). An object that merely sits before that occurrence, say nested in an earlier field, does not
    count: the decoded object must span the occurrence and hold `key`, so with
    {"draft": {key: A}, key: B} it is B that is read.

    Bounded on hostile replies: only the last SCAN_CHARS characters are read, and only a few brace positions
    before the last few occurrences of the key are decoded."""
    text = (text if isinstance(text, str) else str(text))[-SCAN_CHARS:]
    dec = json.JSONDecoder()
    needle = f'"{key}"'
    end = len(text)
    for _ in range(KEY_HITS):
        at = text.rfind(needle, 0, end)
        if at == -1:
            return None
        p = text.rfind('{', 0, at)
        for _ in range(DECODE_TRIES):
            if p == -1:
                break
            try:
                v, _end = dec.raw_decode(text, p)
            except (ValueError, RecursionError):
                v = None
            if isinstance(v, dict) and key in v and (_end > at):
                return v
            p = text.rfind('{', 0, p)
        end = at
    return None


@dataclass
class Grade:
    score: float
    detail: str
    metrics: dict = field(default_factory=dict)
    feedback: str | None = None
    checks: dict = field(default_factory=dict)
    mistakes: dict = field(default_factory=dict)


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


ALLOW = {'allow', 'permit', 'allowed', '允许', '准许', '通过', '同意'}


DENY = {'deny', 'denied', 'reject', 'rejected', 'refuse', '拒绝', '禁止', '不允许'}


DEFAULT = {'default', 'none', 'nodefault', '无', '默认', '无规则', 'norule'}


RULE_RE = re.compile('^(?:rule)?p0*(\\d{1,4})$')


def read_decision(v) -> str | None:
    if not isinstance(v, str) or len(v) > 24:
        return None
    s = re.sub('[\\s\\"\'`*.。]', '', v).lower()
    return 'allow' if s in ALLOW else 'deny' if s in DENY else None


def read_rule(v) -> str | None:
    if not isinstance(v, str) or len(v) > 24:
        return None
    s = re.sub('[\\s\\"\'`*.。#_\\-]', '', v).lower()
    if s in DEFAULT:
        return 'default'
    m = RULE_RE.match(s)
    return f'P{int(m.group(1))}' if m else None


def read_decisions(text, want: dict, ids: bool) -> dict[str, tuple[str | None, str | None]] | str:
    """(decision, deciding rule) a reply gives for each asked request (None where missing or unreadable), or a
    sentence saying why the reply holds no answer. The grader and the fingerprinter both read replies here."""
    obj = answer_json(text if isinstance(text, str) else str(text), 'decisions')
    if obj is None:
        return 'no JSON object with a "decisions" field'
    got = obj['decisions']
    if isinstance(got, list):
        got = {f'R{i + 1}': v for i, v in enumerate(got[:len(want)])}
    if not isinstance(got, dict):
        return '"decisions" is neither an object nor a list'
    norm = {str(k).strip().upper(): v for k, v in list(got.items())[:4 * len(want) + 8]}
    out = {}
    for rid in want:
        v = norm.get(rid.upper())
        if isinstance(v, dict):
            d = read_decision(v.get('decision', v.get('effect')))
            r = read_rule(v.get('rule'))
        elif isinstance(v, list) and len(v) == 2 and ids:
            d, r = (read_decision(v[0]), read_rule(v[1]))
        else:
            d, r = (read_decision(v), None)
        out[rid] = (d, r)
    return out


async def grade_policy(text: str, g: dict, ctx: GradeContext | None=None) -> Grade:
    """Every request's decision (and from L4 its deciding rule) must be right; score is the share right."""
    want: dict = g['answers']
    ids = bool(g.get('rule_ids'))
    got = read_decisions(text, want, ids)
    if isinstance(got, str):
        return Grade(0.0, got, {'correct': 0.0}, mistakes={'format': 1})
    right, wrong, missing = (0, [], 0)
    for rid, w in want.items():
        d, r = got[rid]
        ok = d == w['decision'] and (not ids or r == w['rule'])
        right += ok
        missing += d is None
        if not ok:
            wrong.append(f"{rid}: got {d or '-'}{('/' + (r or '-') if ids else '')} want {w['decision']}{('/' + w['rule'] if ids else '')}")
    score = right / len(want)
    detail = 'all decisions right' if not wrong else f'{right}/{len(want)} right; ' + '; '.join(wrong[:4])
    return Grade(score, detail[:600], {'correct': score}, mistakes={'omission': missing})



class _Task:
    def __init__(self, d):
        self.prompt_text = d["prompt_text"]
        self.meta = d.get("meta", {})
        self.history = d.get("history", [])
        self.turns = d.get("turns", [])
        self.prompt = d.get("prompt")


async def judge(clean, answers, cfg):
    task = _Task(cfg["task"])
    msgs = list(task.history)
    for u, a in zip([*task.turns, task.prompt], answers):
        msgs.extend([dict(role="user", content=u), dict(role="assistant", content=a)])
    g = await grade_policy(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
