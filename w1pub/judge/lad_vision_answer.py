# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import dataclass
from dataclasses import field
from typing import Any
import re
import unicodedata
from functools import lru_cache
import math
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


ANSWER_RE = re.compile('(?:ANSWER|Answer|answer|答案|最终答案)\\s*[:：]\\s*(.+)')


def final_answer(text: str) -> str | None:
    matches = ANSWER_RE.findall(text)
    if not matches:
        return None
    return matches[-1].strip().strip('*`$ 。.').strip()


YN_EXACT = {'是': 'yes', '是的': 'yes', '对': 'yes', '对的': 'yes', '有': 'yes', '不是': 'no', '不对': 'no', '没有': 'no', '无': 'no', '不': 'no'}


YN_NEGATION = [re.compile('(?:不|没|沒|未|无|無)(?:有|会|會|曾|能|再|发生|發生|任何|产生|形成)*(?:相交|交叉|交点|交點|碰到|接触|接觸)'), re.compile("(?:\\bnot|\\bnever|\\bno|n't)\\s+(?:(?:actually|really|ever|even|quite|do|does|did)\\s+)*(?:cross|intersect|meet|touch)[a-z]*")]


MAX_SCAN = 50000


MAX_ANSWER = 500


PAREN_RE = re.compile('\\([^()]*\\)|（[^（）]*）|\\[[^\\[\\]]*\\]')


NUM_RE = re.compile('-?\\d+(?:,\\d{3})*(?:\\.\\d+)?|-?\\.\\d+')


TEXT_STRIP_RE = re.compile('[\\s\\-‐‑‒–—―−﹣_.,:;\'\\"`*()\\[\\]{}<>“”‘’「」『』：；，。、·/|]+')


MONEY_RE = re.compile('\\d+(?:,\\d{3})*\\.\\d{1,2}(?!\\d)')


LATEX_RE = re.compile('\\\\(?:boxed|fbox|text|textbf|textrm|texttt|mathrm|mathbf|mbox)\\s*\\{([^{}]*)\\}')


RESULT_SPLIT_RE = re.compile('=>|->|~=|[=≈≃≒→⇒]')


SUPERSCRIPTS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺', '0123456789-+')


SUPERSCRIPT_RE = re.compile('(?<=\\d)([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)')


POWER_RE = re.compile('(?<![\\w.])(\\d+(?:\\.\\d+)?)\\s*(?:[x×*·]\\s*10\\s*(?:\\^|\\*\\*)\\s*([+-]?\\d{1,2})|(?:\\^|\\*\\*)\\s*([+-]?\\d{1,2})|[eE]([+-]?\\d{1,2}))(?![\\w.])')


LEAD_IN_RE = re.compile('(?i)\\bis\\b|\\breads\\b|[:：=]|是|为|為')


REJECTED_AMOUNT_RE = re.compile('(?i)(?:\\binstead\\s+of|\\brather\\s+than|\\bnot|\\bwas|\\bprinted(?:\\s+as)?|\\bfrom|\\bshown\\s+as|\\blisted\\s+as|而不是|而非|不是|原为|原来是|印的是|打印的是|印成|误为|错为|写成)\\s*[:：]?\\s*[$¥￥]?\\s*\\d[\\d,]*(?:\\.\\d+)?')


EN_NUMBER_WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split())} | {'none': 0}


ZH_DIGITS = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


ZH_NUMBER_RE = re.compile('(?<![零〇一二两三四五六七八九十])([零〇一二两三四五六七八九十]{1,3})(?=个|条|对|处|次|根|只|项|[\\s。.，,！!]|$)')


def answer_text(text) -> tuple[str, bool]:
    """The final ANSWER line (True), else the last non-empty line (False), with LaTeX wrappers removed."""
    text = str(text or '')[-MAX_SCAN:]
    ans = final_answer(text)
    explicit = ans is not None
    if not explicit:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        ans = lines[-1] if lines else ''
    ans = ans[:MAX_ANSWER]
    for _ in range(5):
        new = LATEX_RE.sub(' \\1 ', ans)
        if new == ans:
            break
        ans = new
    ans = re.sub('\\\\[()\\[\\]]', ' ', ans).replace('$', ' ').strip()
    return (ans, explicit)


def strip_asides(s: str) -> str:
    """Drops bracketed asides, e.g. '7 (3 big, 4 small)' -> '7'."""
    s = unicodedata.normalize('NFKC', s)
    for _ in range(20):
        new = PAREN_RE.sub(' ', s)
        if new == s:
            break
        s = new
    return s.strip()


def _power(m: re.Match) -> str:
    try:
        base = float(m.group(1))
        if m.group(2) is not None:
            v = base * 10.0 ** int(m.group(2))
        elif m.group(3) is not None:
            v = base ** int(m.group(3))
        else:
            v = base * 10.0 ** int(m.group(4))
    except (OverflowError, ZeroDivisionError, ValueError):
        return ' '
    return f' {v:.6f} ' if isinstance(v, float) and math.isfinite(v) and (abs(v) < 1000000000000.0) else ' '


def _numbers(s: str) -> list[float]:
    out = set()
    for m in NUM_RE.findall(POWER_RE.sub(_power, s)):
        try:
            v = float(m.replace(',', ''))
        except ValueError:
            continue
        if math.isfinite(v) and abs(v) < 1000000000000.0:
            out.add(round(v, 6))
    return sorted(out)


def numbers_in(s: str, words: bool=False) -> list[float]:
    """Distinct finite numbers. With 'a = b' (or ≈, →) only the last part that holds a number counts,
    so '12/11 ≈ 1.09' is 1.09 and '7 = seven' is 7. Powers are evaluated: '10^3', '10³' (superscripts
    must be turned into '^' before NFKC), '1e3'. `words` also reads 'seven' or '七个' when no digit is given."""
    parts = RESULT_SPLIT_RE.split(s)
    for part in reversed(parts):
        if (nums := _numbers(part)):
            return nums
    if words:
        for part in reversed(parts):
            if (nums := number_words_in(part)):
                return nums
    return []


def _zh_int(s: str) -> int | None:
    if '十' in s:
        a, _, b = s.partition('十')
        tens = ZH_DIGITS.get(a) if a else 1
        ones = ZH_DIGITS.get(b) if b else 0
        return None if tens is None or ones is None else tens * 10 + ones
    return ZH_DIGITS.get(s) if len(s) == 1 else None


def number_words_in(s: str) -> list[float]:
    """Whole numbers written as words ('seven', '七个'); used only when an answer has no digits."""
    vals = {EN_NUMBER_WORDS[w] for w in re.findall('[a-z]+', s.lower()) if w in EN_NUMBER_WORDS}
    vals |= {v for m in ZH_NUMBER_RE.findall(s) if (v := _zh_int(m)) is not None}
    return sorted((float(v) for v in vals))


@lru_cache(maxsize=1 << 16)
def _label_pattern(syn: str) -> tuple[int, re.Pattern] | None:
    """A synonym's length and compiled pattern, cached: ladder label sets hold thousands of synonyms,
    more than the re module's own cache keeps."""
    syn = unicodedata.normalize('NFKC', syn).lower().strip()
    if not syn:
        return None
    body = '\\s*'.join((re.escape(w) for w in syn.split()))
    if syn.isascii():
        body = f'(?<![a-z0-9]){body}(?![a-z0-9])'
    return (len(syn), re.compile(body))


def labels_in(s: str, labels: dict[str, list[str]]) -> list[str]:
    """Which labels a string mentions. Longer synonyms are matched first and consumed, so '不相交' is
    not also read as '相交'; Latin words need word boundaries, so 'no' does not match 'north'."""
    s = unicodedata.normalize('NFKC', s).lower().replace('’', "'")
    pats = []
    for lab, syns in labels.items():
        for syn in dict.fromkeys([lab, *syns]):
            if (got := _label_pattern(str(syn))):
                pats.append((*got, lab))
    found: list[str] = []
    for _, rx, lab in sorted(pats, key=lambda p: (-p[0], p[1].pattern)):
        if rx.search(s):
            if lab not in found:
                found.append(lab)
            s = rx.sub(' ', s)
    return found


def norm_text(s: str) -> str:
    return TEXT_STRIP_RE.sub('', unicodedata.normalize('NFKC', str(s)).upper())


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def unbracketed(ans: str) -> str:
    """The answer without its bracketed asides. When that leaves nothing, the whole answer was in brackets
    ('(8)', '[left]'), so only the outer brackets go: '(7) (8)' still reads as two numbers."""
    return strip_asides(ans) or unicodedata.normalize('NFKC', ans).strip(' ()[]')


def _grade_number(ans: str, g: dict) -> Grade:
    ans = SUPERSCRIPT_RE.sub(lambda m: '^' + m.group(1).translate(SUPERSCRIPTS), ans)
    nums = numbers_in(unbracketed(ans), words=g.get('kind') == 'int')
    if not nums:
        return Grade(0.0, 'no number in the answer', {'parsed': 0.0, 'hedged': 0.0})
    if len(nums) > 1:
        shown = ', '.join((f'{v:g}' for v in nums[:6]))
        return Grade(0.0, f'hedged: several values ({shown})', {'parsed': 1.0, 'hedged': 1.0})
    got, want = (nums[0], float(g['answer']))
    tol = float(g.get('tolerance', 0) or 0)
    if g.get('kind') == 'int':
        good = got.is_integer() and got == want
    else:
        good = abs(got - want) <= tol + 1e-09
    metrics = {'parsed': 1.0, 'hedged': 0.0}
    if g.get('kind') == 'int':
        metrics['abs_error'] = min(abs(got - want), 100.0)
    if 'visual' in g:
        vis = float(g['visual'])
        metrics['fooled_by_axis'] = float(not good and abs(got - vis) <= max(0.1 * abs(vis), tol))
    detail = f'got {got:g}, expected {want:g}' + (f' ± {tol:g}' if tol else '')
    return Grade(float(good), detail, metrics)


def _yes_no(s: str) -> str:
    """Rewrites negated crossings to 'no' and maps a whole-answer 是/不是 to yes/no."""
    s = unicodedata.normalize('NFKC', s).lower().replace('’', "'")
    bare = re.sub('[\\s。.!！,，、]+', '', s)
    if bare in YN_EXACT:
        return YN_EXACT[bare]
    for rx in YN_NEGATION:
        s = rx.sub(' no ', s)
    return s


IGNORED = '\x00ignored'


def _grade_label(ans: str, g: dict) -> Grade:
    """One label. `ignore` (ladders) lists phrases that name something other than the answer, such as
    the object a question is about: they are matched like labels, longest first, and then dropped, so
    'the shape nearest the red circle is blue' reads as blue, and 粉红色五角星 is still the pink star."""
    s = unbracketed(ans)
    if set(g['labels']) == {'yes', 'no'}:
        s = _yes_no(s)
    bare = re.fullmatch('\\s*0*(\\d{1,3})[\\s.。]*', s)
    if g.get('bare_number') and bare:
        s = g['bare_number'].format(bare.group(1))
    labels = {**g['labels'], IGNORED: g['ignore']} if g.get('ignore') else g['labels']
    found = [lab for lab in labels_in(s, labels) if lab != IGNORED]
    if not found:
        return Grade(0.0, f'no recognised answer in {ans[:60]!r}', {'parsed': 0.0, 'hedged': 0.0})
    if len(found) > 1:
        return Grade(0.0, f"hedged: {', '.join(found[:6])}", {'parsed': 1.0, 'hedged': 1.0})
    good = found[0] == g['answer']
    return Grade(float(good), f"got {found[0]}, expected {g['answer']}", {'parsed': 1.0, 'hedged': 0.0})


def _grade_text(ans: str, g: dict) -> Grade:
    want = norm_text(g['answer'])
    plain = strip_asides(ans) or ans
    got = norm_text(plain)
    if not got:
        return Grade(0.0, 'empty answer', {'parsed': 0.0, 'hedged': 0.0, 'cer': 1.0})
    cands = [got] + [got[len(p):] for p in map(norm_text, g.get('prefixes', [])) if p and got.startswith(p)]
    tail = norm_text(LEAD_IN_RE.split(plain)[-1])
    if tail and tail != got:
        cands.append(tail)
    good = want in cands
    best = min(cands, key=lambda c: edit_distance(c[:4 * len(want) + 20], want))
    cer = 0.0 if good else min(1.0, edit_distance(best[:4 * len(want) + 20], want) / max(1, len(want)))
    return Grade(float(good), f"got {best[:40]!r}, expected {g['answer']!r}", {'parsed': 1.0, 'hedged': 0.0, 'cer': round(cer, 4)})


def _amounts(s: str) -> list[float]:
    """Amounts in the last part (after '=', '≈' or '→') that has any, leaving out rejected ones."""
    for part in reversed(RESULT_SPLIT_RE.split(s)):
        part = REJECTED_AMOUNT_RE.sub(' ', part)
        money = MONEY_RE.findall(part) or NUM_RE.findall(part)
        if (found := sorted({round(float(m.replace(',', '')), 2) for m in money if _finite(m)})):
            return found
    return []


RECEIPT_HEDGE_RE = re.compile('(?<![a-z])(?:or|either|maybe|perhaps|possibly)(?![a-z])|或|可能|也许', re.I)


def _grade_receipt(ans: str, g: dict) -> Grade:
    """Half for naming the wrong line, half for its correct amount; each must be a single candidate.
    The item is looked for before the last ';' and the amount after it, falling back to the other side
    when one side has none, so 'Honey; 3.00' and '3.00; Honey' both read."""
    s = unbracketed(ans)
    head, sep, tail = s.rpartition(';')
    if not sep:
        head, tail = (s, s)
    names = {name: [name] for name in g['items']}
    items = labels_in(head, names) or labels_in(tail, names)
    extra = [x for x in labels_in(tail, names) if x not in items] if sep else []
    amounts = _amounts(tail) or _amounts(head)
    money = {round(float(m.replace(',', '')), 2) for m in MONEY_RE.findall(REJECTED_AMOUNT_RE.sub(' ', s)) if _finite(m)}
    two_answers = len(money) > 1 and (s.count(';') > 1 or RECEIPT_HEDGE_RE.search(s) is not None)
    item_ok = items == [g['item']] and (not extra)
    amount_ok = len(amounts) == 1 and abs(amounts[0] - float(g['answer'])) < 0.005 and (not two_answers)
    hedged = len(items) > 1 or len(amounts) > 1 or bool(extra) or two_answers
    items = items + extra
    parts = [f"item {('ok' if item_ok else repr(', '.join(items)[:40] or 'missing'))}", f"amount {('ok' if amount_ok else ', '.join((f'{a:.2f}' for a in amounts[:4])) or 'missing')}"]
    return Grade(0.5 * item_ok + 0.5 * amount_ok, '; '.join(parts) + f" (expected {g['item']}; {float(g['answer']):.2f})", {'parsed': float(bool(items or amounts)), 'hedged': float(hedged), 'item_ok': float(item_ok), 'amount_ok': float(amount_ok)})


def _finite(m: str) -> bool:
    try:
        return math.isfinite(float(m.replace(',', '')))
    except ValueError:
        return False


GRADE_KINDS = {'int': _grade_number, 'number': _grade_number, 'label': _grade_label, 'text': _grade_text, 'receipt': _grade_receipt}


def assess(text, g: dict) -> Grade:
    ans, explicit = answer_text(text)
    grade = GRADE_KINDS[g.get('kind', 'number')](ans, g)
    if not explicit and grade.score > 0:
        grade.detail += ' (no ANSWER line; used the last line)'
    return grade


async def grade_vision(text: str, g: dict, ctx: GradeContext | None=None) -> Grade:
    """One clear answer per question: numbers within an axis-based tolerance, labels and strings exactly."""
    return assess(text, g)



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
    g = await grade_vision(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
