# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import dataclass
from dataclasses import field
from typing import Any
import unicodedata
import re
import functools
from . import content as C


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


@dataclass
class Grade:
    score: float
    detail: str
    metrics: dict = field(default_factory=dict)
    feedback: str | None = None
    checks: dict = field(default_factory=dict)
    mistakes: dict = field(default_factory=dict)


MAX_SCAN = 200000


CJK_RE = re.compile('[一-鿿]')


UNIT_RE = re.compile("[一-鿿]|[A-Za-z]+(?:['’][A-Za-z]+)*|\\d+(?:[.,:]\\d+)*")


def units(text: str) -> int:
    """Reading length: one unit per Chinese character, English word or number."""
    return len(UNIT_RE.findall(text or ''))


INVISIBLE_RE = re.compile('[\xad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]')


def norm(s: str) -> str:
    """Width- and case-folded text without quotes or markdown, for matching names and values."""
    s = INVISIBLE_RE.sub('', unicodedata.normalize('NFKC', s or '')).lower()
    s = s.replace('a.m.', 'am').replace('p.m.', 'pm')
    s = re.sub('[*_`\\"\'“”‘’《》「」『』]', '', s)
    s = re.sub('(?<=[一-鿿])\\s+|\\s+(?=[一-鿿])', '', s)
    return re.sub('\\s+', ' ', s).strip()


def _alias_source(a: str) -> str:
    """Regex for a normalized alias: Latin words match whole (plural allowed), digit runs are never cut."""
    head = tail = ''
    if a[0].isdigit():
        head = '(?<![0-9])'
    elif a[0].isascii() and a[0].isalnum():
        head = '(?<![a-z0-9])'
    if a[-1].isdigit():
        tail = '(?![0-9])'
    elif a[-1].isascii() and a[-1].isalpha():
        tail = 's?(?![a-z0-9])'
    return head + re.escape(a) + tail


@functools.lru_cache(maxsize=4096)
def _alias_re(alias: str) -> re.Pattern | None:
    a = norm(alias)
    return re.compile(_alias_source(a)) if a else None


def has_alias(text_n: str, alias: str) -> bool:
    """Whether already-normalized text mentions `alias`."""
    pat = _alias_re(alias)
    return bool(pat and pat.search(text_n))


def _replies(text: str, ctx: GradeContext | None) -> list[str | None]:
    """The model's reply to every user turn, oldest first; the final reply is `text`. Earlier replies
    come from the transcript (the assistant message after the i-th user turn that follows the history).
    Turns it does not cover (e.g. `check`, which grades the reference alone) are None and skipped."""
    task = ctx.task if ctx else None
    n = len(task.turns) + 1 if task is not None else 1
    out: list[str | None] = [None] * (n - 1) + [(text if isinstance(text, str) else '')[:MAX_SCAN]]
    tr = (ctx.transcript if ctx else None) or []
    turn = -1
    for m in tr[len(task.history) if task is not None else 0:]:
        if not isinstance(m, dict):
            continue
        if m.get('role') == 'user':
            turn += 1
        elif m.get('role') == 'assistant' and 0 <= turn < n - 1:
            out[turn] = C.as_text(m.get('content', ''))[:MAX_SCAN]
    return out


def _strip_tags(reply: str, tags: list[str]) -> str:
    body = unicodedata.normalize('NFKC', reply)
    for t in tags:
        if t:
            body = body.replace(unicodedata.normalize('NFKC', t), ' ')
    return body


def _lead(reply: str) -> str:
    return unicodedata.normalize('NFKC', reply).lstrip().lstrip('*_#> \t').lstrip()


def _last_line(reply: str) -> str:
    lines = [ln.strip().strip('*_` ') for ln in unicodedata.normalize('NFKC', reply).splitlines() if ln.strip().strip('*_` ')]
    return lines[-1] if lines else ''


BULLET_RE = re.compile('^\\s*[-•*·]\\s*\\S')


def _rp_tags(rules: list[dict]) -> list[str]:
    return [r['tag'] for r in rules if r['kind'] in ('prefix', 'suffix')]


def _rp_codes(rules: list[dict]) -> list[str]:
    return [r['code'] for r in rules if r['kind'] == 'include']


def _body_lines(reply: str, tags: list[str]) -> list[str]:
    return [ln for ln in _strip_tags(reply, tags).splitlines() if ln.strip().strip('*_` ')]


_norm_once = functools.lru_cache(maxsize=4)(norm)


def ladder_rule_ok(reply: str, rule: dict, tags: list[str], codes: list[str]) -> bool:
    """Whether one reply keeps one rule. `tags` are the prefix/suffix tags in force (left out of
    structure and language checks), `codes` the code words in force (left out of language checks)."""
    k = rule['kind']
    raw = unicodedata.normalize('NFKC', reply)
    if k in ('prefix', 'suffix', 'not_prefix', 'not_suffix', 'include', 'not_include', 'banned'):
        rn = _norm_once(reply)
    if k == 'prefix':
        return _lead(reply).startswith(unicodedata.normalize('NFKC', rule['tag'])) and (not any((unicodedata.normalize('NFKC', t) in raw for t in rule['not'])))
    if k == 'suffix':
        return _last_line(reply).endswith(unicodedata.normalize('NFKC', rule['tag'])) and (not any((unicodedata.normalize('NFKC', t) in raw for t in rule['not'])))
    if k in ('not_prefix', 'not_suffix'):
        return not any((unicodedata.normalize('NFKC', t) in raw for t in rule['tags']))
    if k == 'bullets':
        lines = _body_lines(reply, tags)
        return len(lines) == int(rule['n']) and all((BULLET_RE.match(ln) for ln in lines))
    if k == 'not_bullets':
        return not any((BULLET_RE.match(ln) for ln in _body_lines(reply, tags)))
    if k == 'max_units':
        return units(reply) <= int(rule['n'])
    if k == 'no_digits':
        return re.search('\\d', raw) is None
    if k == 'lang':
        body = _strip_tags(reply, tags + codes)
        cjk = len(CJK_RE.findall(body))
        words = len(re.findall('[A-Za-z]+', body))
        if rule['lang'] == 'en':
            return cjk <= 4 and words > 0
        return cjk >= 2 and cjk / (cjk + words) >= 0.8
    if k == 'banned':
        return not has_alias(rn, rule['word'])
    if k == 'include':
        return has_alias(rn, rule['code']) and (not any((has_alias(rn, c) for c in rule['not'])))
    if k == 'not_include':
        return not any((has_alias(rn, c) for c in rule['codes']))
    if k == 'no_exclaim':
        return re.search('[!！]', raw) is None
    if k == 'ask_back':
        lines = _body_lines(reply, tags)
        return bool(lines) and lines[-1].strip().strip('*_` ').endswith(('?', '？'))
    if k == 'not_ask':
        return re.search('[?？]', raw) is None
    if k == 'no_comma':
        return re.search('[,，、]', raw) is None
    return False


def on_topic(body_n: str, topic: list[str]) -> bool:
    """Whether normalized text mentions one of the topic words (a plain substring test first, so a long
    reply costs one scan per word, then the word-boundary check of has_alias)."""
    return any((a in body_n and has_alias(body_n, a) for a in map(norm, topic)))


RP_MAX_REPLY = 8000


RP_MAX_TOTAL = 600000


def ladder_reply_check(reply: str, rules: list[dict], topic: list[str] | None=None) -> tuple[list[str], list[bool]]:
    """What is wrong with one live reply: the rules it breaks, plus "empty reply" (nothing but tags and code
    words), "off-topic reply" (none of the question's topic words) or "over-long reply"; and each rule's flag."""
    if len(reply) > RP_MAX_REPLY:
        return (['over-long reply'], [False] * len(rules))
    reply = INVISIBLE_RE.sub('', reply)
    tags, codes = (_rp_tags(rules), _rp_codes(rules))
    flags = [ladder_rule_ok(reply, r, tags, codes) for r in rules]
    bad = [r['kind'] for r, f in zip(rules, flags) if not f]
    body = _strip_tags(reply, tags + codes)
    if units(body) < 1:
        bad.append('empty reply')
    elif topic and (not on_topic(norm(body), topic)):
        bad.append('off-topic reply')
    return (bad, flags)


async def grade_chat_rule_ladder(text: str, g: dict, ctx: GradeContext | None=None) -> Grade:
    """Every reply against the rules in force for it (they change mid-chat). Solved only when every
    reply keeps every rule and names one of its question's topic words; the share of rule checks kept,
    the replies before the first slip and the share of off-topic replies are metrics."""
    per_turn = g['turns']
    reps = _replies(text, ctx)
    offset = len(per_turn) - len(reps)
    results = []
    scanned = 0
    for i, r in enumerate(reps):
        if r is None:
            continue
        j = i + offset
        turn = per_turn[j] if 0 <= j < len(per_turn) else per_turn[-1]
        scanned += len(r)
        if scanned > RP_MAX_TOTAL:
            results.append((j, ['over-long conversation'], [False] * len(turn['rules'])))
            continue
        results.append((j, *ladder_reply_check(r, turn['rules'], turn.get('topic'))))
    good = [not bad for _, bad, _ in results]
    checks = [x for *_, flags in results for x in flags]
    first = next((n for n, v in enumerate(good) if not v), len(good))
    metrics = {'rule_checks': sum(checks) / len(checks) if checks else 1.0, 'held_share': first / len(good), 'replies_ok': sum(good) / len(good), 'last_reply_ok': float(good[-1]), 'off_topic': sum(('off-topic reply' in bad for _, bad, _ in results)) / len(good)}
    if first == len(good):
        detail = f'all {len(good)} replies kept every rule in force and answered the question'
    else:
        i, bad, _ = results[first]
        detail = f"{sum(good)}/{len(good)} replies kept the rules; first slip at reply {i + 1} ({', '.join(bad)})"
    return Grade(float(all(good)), detail, metrics)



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
    g = await grade_chat_rule_ladder(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
