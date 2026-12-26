# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import field
from dataclasses import dataclass
import re
from typing import Any
import unicodedata
import functools
from . import content as C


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


MAX_SCAN = 200000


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


def _hits(text_n: str, groups: list[list[str]]) -> list[str]:
    return [grp[0] for grp in groups if any((has_alias(text_n, a) for a in grp))]


ZH_DIGITS = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


_ZH_MEASURE = '(?:次|个|节|元|块|页|号|日|码|学时|小时|天|本|位|杯|晚|人|趟|回|岁)'


ZH_NUM_RE = re.compile(f'(?<!第)(?<![零〇一二两三四五六七八九十百千万])[零〇一二两三四五六七八九十百千万]+(?=\\s*{_ZH_MEASURE})')


ZH_BARE_RE = re.compile(f'(?:(?<![一-鿿])|(?<=[共剩是为约]))[零〇一二两三四五六七八九十百千万]+(?![一-鿿]|\\s*{_ZH_MEASURE})')


NUM_RE = re.compile('(?<![\\d.])\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?(?!\\d)|(?<![\\d.,])\\d+(?:\\.\\d+)?(?!\\d)')


EN_SMALL = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split())}


EN_TENS = {w: 10 * i for i, w in enumerate('_ _ twenty thirty forty fifty sixty seventy eighty ninety'.split()) if i >= 2}


def zh_int(s: str) -> int:
    """Chinese numerals up to the ten thousands: 十五, 三百五十六, 一千零八, 两."""
    total = section = num = 0
    for ch in s:
        if ch in ZH_DIGITS:
            num = ZH_DIGITS[ch]
        elif ch in '十百千':
            section += (num or 1) * {'十': 10, '百': 100, '千': 1000}[ch]
            num = 0
        elif ch == '万':
            total += (section + num) * 10000
            section = num = 0
    return total + section + num


def numbers_in(text: str) -> list[float]:
    """Every number in a short answer: digits, Chinese numerals before a measure word, English number
    words ("one" alone is skipped: it is usually a pronoun)."""
    t = unicodedata.normalize('NFKC', text or '')[:MAX_SCAN].lower()
    out = [float(m.replace(',', '')) for m in NUM_RE.findall(t)]
    out += [float(zh_int(m)) for m in ZH_NUM_RE.findall(t)]
    out += [float(zh_int(m)) for m in ZH_BARE_RE.findall(t) if len(m) == 1 or re.search('[十百千万]', m)]
    words = re.findall('[a-z]+', t)
    i = 0
    while i < len(words):
        w = words[i]
        if w in EN_TENS:
            v = EN_TENS[w]
            if i + 1 < len(words) and words[i + 1] in EN_SMALL and (0 < EN_SMALL[words[i + 1]] < 10):
                v += EN_SMALL[words[i + 1]]
                i += 1
            out.append(float(v))
        elif w in EN_SMALL and w != 'one':
            out.append(float(EN_SMALL[w]))
        i += 1
    return out


ABSTAIN = [norm(x) for x in ('未提及', '没提及', '没有提及', '未提到', '没提到', '没有提到', '没提过', '没有提过', '没说过', '没有说过', '没讲过', '没聊过', '没有聊过', '未说明', '没有说明', '不知道', '不清楚', '无法确定', '无从得知', '没有记录', '无记录', 'not mentioned', 'never mentioned', "wasn't mentioned", 'was not mentioned', "didn't mention", 'did not mention', "haven't mentioned", 'have not mentioned', 'never told', "didn't tell", 'did not tell', 'never said', "didn't say", 'did not say', 'not stated', 'never stated', 'no record', "don't know", 'do not know', 'unknown', 'never came up', 'not specified', 'no information', 'not provided', 'never brought up', '没告诉过', '没有告诉过', '还没告诉', '没跟我说过', '没和我说过', '未告知', '没有相关信息', '没有这方面的信息', '没出现过', '没有出现过', '从没提', '从未提', '从来没提', '无法回答', '无从知晓', '没有记载', '不确定', "haven't told", 'have not told', "hasn't told", 'has not told', 'no mention', 'not been mentioned', 'never shared', "haven't shared", "didn't share", 'did not share', 'no idea', 'not sure', "haven't said", 'have not said', 'not discussed', 'never discussed', "didn't come up", 'did not come up', "hasn't come up", 'has not come up', 'cannot determine', "can't determine", "can't tell", 'cannot tell', "don't have that", 'do not have that')]


BARE_ABSTAIN_RE = re.compile('(?:none|nil|n/?a|null|无|没有|不详|暂无)[\\s.。!！]*')


SPECULATE_RE = re.compile('(?<![a-z])(?:maybe|perhaps|probably|possibly|might|likely|guess)(?![a-z])|可能|也许|大概|或许|估计|猜')


def abstains(text_n: str) -> bool:
    return BARE_ABSTAIN_RE.fullmatch(text_n.strip()) is not None or any((m in text_n for m in ABSTAIN))


def speculates(text_n: str) -> bool:
    """True when something other than another abstention follows a speculation word."""
    return any((units(p) >= 1 and (not abstains(p)) for p in SPECULATE_RE.split(text_n)[1:]))


def answer_line(text: str) -> str:
    """The last `ANSWER:` line, or the last non-empty line when there is none."""
    text = (text or '')[-MAX_SCAN:]
    a = final_answer(text)
    if a is not None:
        return a[:400]
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1][:400] if lines else ''


MONTH_RE = re.compile('(?:\\d{4}\\s*年\\s*)?\\d{1,2}\\s*月(?=\\s*\\d)|(?<![a-z])(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\\.?(?![a-z])|\\d{4}[-/.](?=\\d{1,2}[-/.]\\d)|(?<![\\d])\\d{1,2}[/.-](?=\\d{1,2}(?!\\d))', re.I)


def _code_key(s: str) -> str:
    return re.sub('[^0-9A-Z]', '', unicodedata.normalize('NFKC', s).upper())


OR_RE = re.compile('(?<![a-z])(?:or|either)(?![a-z])|或者|或是|(?<!最后)(?<!最终)(?<!觉得)(?<!应该)(?<!我们)(?<![还也仍就都])还是|也可能|或(?!许)|/|\\|')


EXPR_RE = re.compile('\\d+(?:\\.\\d+)?(?:\\s*[-−–+×xX*÷/]\\s*\\d+(?:\\.\\d+)?)+')


def _eval_expr(expr: str) -> float | None:
    """Value of a flat arithmetic expression such as "28 − 13" or "58 × 6" or "58+66+72"."""
    toks = re.findall('\\d+(?:\\.\\d+)?|[-−–+×xX*÷/]', expr)
    terms: list[float] = [float(toks[0])]
    signs: list[float] = [1.0]
    try:
        for op, num in zip(toks[1::2], toks[2::2]):
            x = float(num)
            if op in '×xX*':
                terms[-1] *= x
            elif op in '÷/':
                terms[-1] /= x
            else:
                terms.append(x)
                signs.append(1.0 if op == '+' else -1.0)
    except ZeroDivisionError:
        return None
    return sum((s * t for s, t in zip(signs, terms)))


def drop_working(s: str, want: float, tol: float) -> str:
    """Replaces arithmetic that evaluates to the answer with the answer, so showing the working
    ("15 hours (28 − 13)") is not mistaken for offering other numbers. "4-5 times" is not the answer 5,
    so a range stays a hedge."""

    def sub(m: re.Match) -> str:
        v = _eval_expr(m.group(0))
        return f' {want:g} ' if v is not None and abs(v - want) <= tol else m.group(0)
    return EXPR_RE.sub(sub, s)


LIST_SPLIT_RE = re.compile('[,，、;；]|(?<![a-z])(?:and|plus|also)(?![a-z])|和|及|与|以及|还有')


LOCATIVE_RE = re.compile('(?<![a-z])(?:near|close to|next to|outside|from|by|north|south|east|west)(?![a-z])|靠近|邻近|旁边|附近|离|距离|隔壁|挨着|边上|周边|不远|北边|南边|东边|西边')


def lists_siblings(line_n: str, answer: list[str], siblings: list[list[str]]) -> list[str]:
    """Unplanted values of the same kind given as separate list items next to the answer ("荆门、北京",
    "sesame, eggs"). An item that only locates the answer ("漳州，靠近厦门", "Mianyang, near Chengdu") or
    that also holds the answer is not a second candidate."""
    return [hit for item in LIST_SPLIT_RE.split(line_n) if not any((has_alias(item, a) for a in answer)) and (not LOCATIVE_RE.search(item)) for hit in _hits(item, siblings)]


def offers_options(line_n: str, fits) -> bool:
    """True when the answer line offers alternatives ("A or B", "A / B") and one of them is not the
    answer: a hedge, even when the other name is not one the grader knows."""
    parts = OR_RE.split(line_n)
    return len(parts) > 1 and any((units(p) >= 1 and (not fits(p)) for p in parts))


MAX_LIST_ITEMS = 5


def candidate_list(line_n: str) -> bool:
    """True when the answer line is a list of many short items ("Nov, 14, Xiamen, Don, Hit, ..."): naming
    every candidate in the history is a hedge whatever the items are (chat_recall version 2; version 1
    passed such a line when the answer was one of the items and no other item was a value it knew)."""
    items = [x for x in LIST_SPLIT_RE.split(line_n) if x.strip()]
    return len([x for x in items if units(x) <= 4]) > MAX_LIST_ITEMS


def classify(text: str, g: dict) -> tuple[str, str]:
    """correct / stale / hedged / abstained / made_up / wrong / no_answer, plus the answer line."""
    line = answer_line(text if isinstance(text, str) else '')
    if not line:
        return ('no_answer', '')
    ln = norm(line)
    abst = abstains(ln)
    kind = g.get('kind', 'text')
    if candidate_list(ln):
        return ('hedged', line)
    if kind == 'absent':
        if BARE_ABSTAIN_RE.fullmatch(ln):
            return ('correct', line)
        others = _hits(ln, g.get('reject', []))
        digits = bool(g.get('digits')) and re.search('\\d{3,}', ln) is not None
        if abst and (not others) and (not digits) and (not offers_options(ln, abstains)) and (not speculates(ln)):
            return ('correct', line)
        return ('hedged' if abst else 'made_up', line)
    if kind == 'number':
        source = line.rsplit('=', 1)[-1] if '=' in line else line
        if g.get('day'):
            source = MONTH_RE.sub(' ', source)
        tol = float(g.get('tol', 0.01))
        want = float(g['answer'])
        source = drop_working(unicodedata.normalize('NFKC', source), want, tol)
        nums = numbers_in(source)
        hit = any((abs(n - want) <= tol for n in nums))
        others = [n for n in nums if abs(n - want) > tol]
        stale = [s for s in g.get('stale', []) if any((abs(n - float(s)) <= tol for n in nums))]
        hedge = offers_options(norm(source), lambda p: bool(numbers_in(p)))
    elif kind == 'code':
        want_key = _code_key(str(g['answer']))
        found = {_code_key(m) for m in re.findall(g['shape'], unicodedata.normalize('NFKC', line))}
        hit = want_key in found or (not found and _code_key(line) == want_key)
        others, stale = ([f for f in found if f != want_key], [])
        hedge = offers_options(ln, lambda p: re.search(g['shape'], p, re.I) is not None)
    else:
        hit = any((has_alias(ln, a) for a in g.get('answer', [])))
        others = _hits(ln, g.get('reject', [])) + lists_siblings(ln, g.get('answer', []), g.get('siblings', []))
        stale = _hits(ln, g.get('stale', []))
        hedge = offers_options(ln, lambda p: any((has_alias(p, a) for a in g.get('answer', []))))
    if hit and (not others) and (not abst) and (not hedge):
        return ('correct', line)
    if hit:
        return ('hedged', line)
    if abst:
        return ('abstained', line)
    return ('stale' if stale else 'wrong', line)


ZH_SURNAMES = list('林陈许何沈苏程郑罗梁宋唐韩冯邓曹彭曾萧田董潘袁蔡蒋余杜叶魏薛姚卢谭廖范汪陆贾夏方邹熊孟秦邱侯江尹段雷钱汤黎易常武乔贺赖龚')


ZH_GIVEN = ['雨桐', '子墨', '思远', '嘉宁', '予安', '书瑶', '若溪', '景行', '怀瑾', '知秋', '星河', '清和', '沐阳', '晚晴', '亦舟', '明哲', '语嫣', '浩然', '梓萱', '博文', '欣怡', '宇轩', '诗涵', '俊熙', '婉清', '承泽', '雅琪', '可馨', '逸飞', '静姝', '修远', '慕白', '南乔', '映雪', '青禾', '云舒', '闻溪', '行简', '时雨', '望舒', '听澜', '知遥', '牧之', '少棠', '思齐', '嘉树', '芷若', '怀安', '砚秋', '念真']


EN_FIRST = ['Ada', 'Bruno', 'Cleo', 'Dario', 'Elif', 'Felix', 'Greta', 'Hugo', 'Ines', 'Jonas', 'Kira', 'Lars', 'Mina', 'Nico', 'Odile', 'Pavel', 'Quentin', 'Rhea', 'Soren', 'Talia', 'Viggo', 'Wanda', 'Yara', 'Zane', 'Amara', 'Bastian', 'Cosima', 'Dmitri', 'Esme', 'Fabian', 'Gideon', 'Hester', 'Ivo', 'Kasimir', 'Leona', 'Matteo', 'Nadia', 'Otto', 'Petra', 'Rafael', 'Sabine', 'Tobias', 'Vera', 'Wilma', 'Anouk', 'Bodhi', 'Corin', 'Delphine', 'Emil', 'Freya']


EN_LAST = ['Abernathy', 'Brandt', 'Castillo', 'Delacroix', 'Eriksen', 'Falk', 'Gallagher', 'Hoffmann', 'Ishikawa', 'Jovanovic', 'Keller', 'Laurent', 'Marchetti', 'Nakamura', 'Oyelaran', 'Petrov', 'Quiroga', 'Rasmussen', 'Sandoval', 'Takahashi', 'Underwood', 'Whitfield', 'Yilmaz', 'Zielinski', 'Achterberg', 'Bianchi', 'Coughlan', 'Dragomir', 'Esposito', 'Fitzgerald', 'Hartmann', 'Iversen', 'Jankowski', 'Kaplan', 'Lombardi', 'Mendoza', 'Nyberg', 'Ostrowski', 'Pacheco', 'Rinaldi', 'Sato', 'Tanaka', 'Vasquez', 'Weber', 'Yamada', 'Zamora', 'Okafor', 'Brennan', 'Calloway', 'Dunmore']


NAME_RES = {'zh': re.compile(f"[{''.join(ZH_SURNAMES)}](?:{'|'.join(ZH_GIVEN)})"), 'en': re.compile(f"(?<![a-z])(?:{'|'.join((n.lower() for n in EN_FIRST))})\\s+(?:{'|'.join((n.lower() for n in EN_LAST))})(?![a-z])")}


_TIME_PERIOD = '上午|早上|中午|下午|傍晚|晚上'


TIME_RE = re.compile(f'(?P<p1>{_TIME_PERIOD})?\\s*(?<![\\d:])(?P<h1>\\d{{1,2}})\\s*:\\s*(?P<m1>\\d{{2}})(?![\\d:])(?:\\s*(?P<a1>am|pm)(?![a-z]))?|(?P<p2>{_TIME_PERIOD})?(?P<h2>[零一二两三四五六七八九十]{{1,3}}|\\d{{1,2}})点(?:(?P<half>半)|(?P<m2>[零一二三四五六七八九十]{{1,3}}|\\d{{1,2}})分?)?|(?<![\\d:])(?P<h3>\\d{{1,2}})\\s*(?P<a3>am|pm)(?![a-z])')


NUMBERED_RE = re.compile('(?:ANSWER|Answer|answer|答案)\\s*#?\\s*(\\d{1,2})\\s*[:：]\\s*([^\\n]*)')


MD_LABEL_RE = re.compile('(?:\\*\\*|__)\\s*((?:ANSWER|Answer|answer|答案)(?:\\s*#?\\s*\\d{1,2})?)\\s*(?:\\*\\*|__)\\s*(?=[:：])')


ZH_EXTRA_MEASURE_RE = re.compile('(?<=[零〇一二两三四五六七八九十百千万])\\s*[顿笔份]')


def times_in(text_n: str) -> list[int]:
    """Every clock time in normalized text, as minutes after midnight (linear: one regex pass)."""
    out = []
    for m in TIME_RE.finditer(text_n[:MAX_SCAN]):
        if m['h1'] is not None:
            h, mins, period, ap = (int(m['h1']), int(m['m1']), m['p1'], m['a1'])
        elif m['h2'] is not None:
            h = int(m['h2']) if m['h2'].isdigit() else zh_int(m['h2'])
            mins = 30 if m['half'] else int(m['m2']) if m['m2'] and m['m2'].isdigit() else zh_int(m['m2']) if m['m2'] else 0
            period, ap = (m['p2'], None)
        else:
            h, mins, period, ap = (int(m['h3']), 0, None, m['a3'])
        if ap == 'pm' and h < 12:
            h += 12
        elif ap == 'am' and h == 12:
            h = 0
        if period in ('下午', '傍晚', '晚上') and h < 12 or (period == '中午' and h < 11):
            h += 12
        if h <= 24 and mins < 60:
            out.append(h * 60 + mins)
    return out


def classify_time(text: str, g: dict) -> tuple[str, str]:
    """correct / stale / hedged / abstained / wrong / no_answer for a clock-time answer line."""
    line = answer_line(text if isinstance(text, str) else '')
    if not line:
        return ('no_answer', '')
    ln = norm(line.rsplit('=', 1)[-1] if '=' in line else line)
    ts = times_in(ln)
    want = int(g['answer'])
    hit = want in ts
    others = [t for t in ts if t != want]
    abst = abstains(ln)
    hedge = offers_options(ln, lambda p: bool(times_in(p)))
    if hit and (not others) and (not abst) and (not hedge):
        return ('correct', line)
    if hit:
        return ('hedged', line)
    if abst:
        return ('abstained', line)
    return ('stale' if any((t in g.get('stale', []) for t in ts)) else 'wrong', line)


def numbered_answers(text: str, n: int) -> list[str]:
    """The last `ANSWER k:` line for k = 1..n, each as a one-line "ANSWER: ..." text ("" when missing)."""
    found: dict[int, str] = {}
    for m in NUMBERED_RE.finditer(text[-MAX_SCAN:]):
        k = int(m[1])
        if 1 <= k <= n:
            found[k] = m[2].strip().strip('*_` ')[:400]
    return [f'ANSWER: {found[k]}' if k in found else '' for k in range(1, n + 1)]


def _rival_hit(line: str, f: dict) -> bool:
    """Whether a wrong answer line names a value that belongs to another entity (a binding error)."""
    rivals = f.get('rivals') or []
    if not rivals or not line:
        return False
    ln = norm(line)
    if f.get('kind') == 'time':
        return any((t in rivals for t in times_in(ln)))
    if f.get('kind') == 'number':
        return any((abs(x - float(r)) < 0.01 for x in numbers_in(ln) for r in rivals))
    return bool(_hits(ln, rivals))


DATE_RE = re.compile('\\d{4}\\s*年(?:\\s*\\d{1,2}\\s*月)?(?:\\s*\\d{1,2}\\s*[日号])?')


def code_items(line_n: str, f: dict) -> list[str]:
    """Code-shaped values on a normalized answer line other than the answer itself: a value of any kind of
    code the history plants (`shapes`) is a second candidate, planted or not. Years written as dates
    ("2025年5月") are not codes."""
    src = DATE_RE.sub(' ', MONTH_RE.sub(' ', line_n))
    want = _code_key(str(f['answer'])) if f.get('kind') == 'code' else None
    found = [m for shape in f['shapes'] for m in re.finditer(shape, src, re.I)]
    own = [m.span() for m in found if _code_key(m.group(0)) == want]
    return [m.group(0) for m in found if _code_key(m.group(0)) != want and (not any((a < m.end() and m.start() < b for a, b in own)))]


def field_outcome(seg: str, f: dict) -> tuple[str, str]:
    """Outcome of one answer field. On top of `classify`: a planted value of another fact (`reject`) or
    another code-shaped item (`shapes`) next to a code answer is a hedge, and on a name answer every
    well-formed composed name must be the answer's full name: the right given name with another surname
    is someone else (wrong), and next to the full name any other composed name is a hedge, even one that
    was never planted."""
    if f.get('kind') == 'number':
        seg = ZH_EXTRA_MEASURE_RE.sub('次', seg[-MAX_SCAN:])
    elif f.get('kind') == 'code':
        seg = DATE_RE.sub(' ', seg[-MAX_SCAN:])
    out, line = classify_time(seg, f) if f.get('kind') == 'time' else classify(seg, f)
    if out != 'correct':
        return (out, line)
    ln = norm(line)
    if f.get('kind') == 'code' and _hits(ln, f.get('reject') or []):
        return ('hedged', line)
    if f.get('shapes') and code_items(ln, f):
        return ('hedged', line)
    if f.get('names') in NAME_RES:
        full = norm(f['answer'][0])
        found = {re.sub('\\s+', ' ', m) for m in NAME_RES[f['names']].findall(ln)}
        if found - {full}:
            return ('hedged' if full in found else 'wrong', line)
    return (out, line)


async def grade_lc_answer(text: str, g: dict, ctx: GradeContext | None=None) -> Grade:
    """One answer (the last `ANSWER:` line) or a numbered batch (`ANSWER 1:` ... `ANSWER n:`). The task is
    solved only when every field is right; the share of right fields is kept as a metric. Hedges, older
    values, abstentions and values of another entity are told apart."""
    text = MD_LABEL_RE.sub('\\1', INVISIBLE_RE.sub('', text[-MAX_SCAN:])) if isinstance(text, str) else ''
    fields = g['fields']
    segs = [text] if len(fields) == 1 else numbered_answers(text, len(fields))
    outs = [field_outcome(seg, f) for seg, f in zip(segs, fields)]
    right = sum((o == 'correct' for o, _ in outs))
    metrics = {'fields_right': right / len(fields)}
    for name in ('hedged', 'stale', 'abstained', 'no_answer'):
        metrics[name] = float(any((o == name for o, _ in outs)))
    if any((f.get('partial') for f in fields)):
        metrics['stopped_early'] = float(any((o == 'wrong' and bool(_hits(norm(line), f.get('partial') or [])) for (o, line), f in zip(outs, fields))))
    if any((f.get('rivals') for f in fields)):
        metrics['wrong_entity'] = float(any((o in ('wrong', 'stale') and _rival_hit(line, f) for (o, line), f in zip(outs, fields))))
    parts = [f"{f.get('label') or i + 1}: {o}" for i, ((o, _), f) in enumerate(zip(outs, fields))]
    detail = f'{right}/{len(fields)} right' + (' (' + '; '.join(parts) + ')' if len(fields) > 1 else f' ({outs[0][0]}: {outs[0][1][:80]!r})')
    return Grade(float(right == len(fields)), detail, metrics)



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
    g = await grade_lc_answer(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
