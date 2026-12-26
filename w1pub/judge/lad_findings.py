# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import field
from dataclasses import dataclass
from typing import Any
import re
import json
import ast
import unicodedata
import hashlib
import bisect
from functools import lru_cache
import heapq
from . import content as C


@dataclass
class Grade:
    score: float
    detail: str
    metrics: dict = field(default_factory=dict)
    feedback: str | None = None
    checks: dict = field(default_factory=dict)
    mistakes: dict = field(default_factory=dict)


FIELDS = {'amount': ('amount', '金额', ['line amount', 'value']), 'unit_price': ('unit price', '单价', ['price', '价格']), 'qty': ('quantity', '数量', ['qty', 'billed quantity', '开票数量']), 'subtotal': ('subtotal', '小计', ['sub-total', 'net amount', '不含税金额']), 'tax': ('tax', '税额', ['tax amount', 'tax rate', '税率', '税金']), 'total': ('total', '合计', ['grand total', '总计', '总额', '价税合计']), 'currency': ('currency', '币种', ['货币']), 'date': ('date', '日期', ['期间', 'period']), 'fx': ('exchange rate', '汇率', ['fx', 'fx rate', 'conversion']), 'approver': ('approved by', '审批人', ['approver', 'approval', '批准人', '审批']), 'reviewer': ('reviewed by', '复核人', ['reviewer', 'review', '复核']), 'receipt': ('receipt', '票据', ['invoice', '发票']), 'approvals': ('approvals', '审批记录', ['approval', 'approver', '审批', '批准']), 'requester': ('requester', '申请人', ['raised by', '申请']), 'actual': ('actual', '本月实际', ['this month', '实际', '本月']), 'variance': ('variance', '差异', ['var', 'vs budget', '预算差异']), 'statement': ('statement', '表述', ['commentary', 'comment', 'narrative', '说明', '文字']), 'included': ('included in revenue', '计入本月收入', ['revenue recognition', '收入确认', 'included']), 'base': ('base salary', '基本工资', ['base', 'salary', '底薪']), 'si': ('social insurance', '社保', ['social insurance deduction', '社保扣款', '社会保险']), 'tax_wh': ('income tax withheld', '个税', ['tax', 'withholding', '代扣税', '税额']), 'gross': ('gross pay', '应发工资', ['gross', '应发']), 'net': ('net pay', '实发工资', ['net', '实发']), 'ot_hours': ('overtime hours', '加班时数', ['overtime', 'ot hours', 'ot', '加班']), 'row': ('whole row', '整行', ['entry', 'payment', 'employee', '记录']), 'output_tax': ('output tax', '销项税额', ['tax', '税额']), 'credited': ('input tax credited', '已抵扣进项税', ['credit', 'credited', 'input tax', '抵扣', '进项']), 'rate': ('tax rate', '税率', ['rate']), 'net_cny': ('net amount (CNY)', '不含税金额（人民币）', ['net amount', 'net', '不含税金额', '金额']), 'balance': ('balance', '余额', ['closing balance', '期末余额'])}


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


MAX_TEXT = 60000


HEAD_TEXT = 15000


MAX_FINDINGS = 200


MAX_CLAIMS = 400


CAP_ERRORS = 100


MAX_JSON_FAILS = 400


MAX_PY_FAILS = 20


MAX_TYPES_JSON = 2


MAX_TYPES_FREE = 4


MAX_FIELDS = 3


MAX_ATTACHED = 2


MAX_MENTIONS = 300


TRIE_MIN = 200


DP_MAX_ERRORS = 6


MATCH_EPS = 0.0001


TYPE_WORDS = {'arithmetic': ['arithmetic', 'calculation', 'calculated', 'miscalc', 'footing', 'foot', 'addition', 'sum', 'math', 'extension', '计算', '合计', '加总', '求和', '算术', '相加', '乘积'], 'transposition': ['transpos', 'swapped digit', 'digit swap', 'digits swapped', 'reversed digit', '错位', '颠倒', '倒置', '数位', '位置互换'], 'duplicate': ['duplicat', 'double', 'twice', 'repeated', '重复', '两次'], 'policy': ['policy', 'breach', 'violat', 'over the cap', 'over cap', 'exceeds', 'not allowed', 'not reimbursable', 'non-compliant', 'noncompliant', '制度', '政策', '违规', '违反', '超标', '超出', '不合规', '不予报销', '规定'], 'approval': ['approval', 'approv', 'authori', 'segregation', 'sod', 'sign-off', 'signoff', 'self-approv', '审批', '授权', '职责分离', '不相容', '签批', '批准', '复核'], 'cutoff': ['cut-off', 'cutoff', 'cut off', 'wrong period', 'period', 'timing', 'next month', 'prior month', '跨期', '截止', '期间', '下月', '上月', '期后'], 'unit': ['unit', 'currency', 'uom', 'not converted', 'conversion', '单位', '币种', '货币', '未折算', '折算'], 'rounding': ['rounding', 'rounded', 'round', '舍入', '四舍五入', '尾差'], 'narrative': ['narrative', 'commentary', 'contradict', 'text says', 'memo', 'wording', 'statement', '文字', '叙述', '评述', '说明', '矛盾', '描述'], 'rate': ['rate', 'percentage', '税率', '费率', '汇率', '比例'], 'mismatch': ['mismatch', 'discrepanc', 'does not match', "doesn't match", 'not match', 'differs', 'different from', 'inconsisten', 'disagree', '不符', '不一致', '差异', '不匹配', '对不上']}


ERROR_WORDS = re.compile('error|wrong|incorrect|mistake|should be|should read|discrepanc|mismatch|not match|inconsisten|missing|exceed|duplicat|overstat|understat|overcharg|violat|breach|invalid|not (?:allowed|permitted|reimbursable|converted)|self-approv|outside the|错|有误|不符|不一致|应为|应该|重复|超标|超出|缺少|缺失|违反|违规|不得|不应|不正确|多计|少计|(?<![没无])有问题|存在问题|未折算|不予报销', re.I)


CLEAN_RE = re.compile("\\b(?:no|zero|not any|without any)\\s+(?:\\w+\\s+){0,3}?(?:errors?|issues?|problems?|discrepanc(?:y|ies)|exceptions?|findings?|mistakes?)\\b|\\b(?:did not|didn't|could not|couldn't|cannot|can't)\\s+(?:find|identify|spot|see)\\s+any\\b|\\b(?:everything|all(?: \\w+){0,3}?)\\s+(?:is|are|looks?|appears?|seems?)\\s+(?:to be\\s+)?(?:correct|fine|in order|consistent|accurate)\\b|\\b(?:found\\s+)?nothing\\s+(?:(?:is|was|looks|seems)\\s+)?(?:wrong|amiss|incorrect|to (?:report|flag|correct))\\b|\\ball checks? (?:pass|passed)\\b|未发现|没有发现|未见异常|无异常|没有异常|无错误|没有错误|无问题|没有问题|均正确|全部正确|核对无误|均无误|一切无误|一切正常|全部无误|单据无误|文件无误|未见错误|不存在(?:任何)?(?:错误|问题)", re.I)


NULL_TYPES = {'', 'none', 'no issue', 'no issues', 'no error', 'no errors', 'n/a', 'na', 'null', 'ok', '无', '无问题', '无错误', '没有'}


BULLET = re.compile('^\\s*(?:[-*•·]|\\d{1,2}[.)、]|\\(\\d{1,2}\\)|（\\d{1,2}）|[①-⑳]|[一二三四五六七八九十]{1,2}[、.])\\s*')


CORRECTION = re.compile('(?:should be|should read|should have been|correct(?:ed)?\\s*(?:value|amount|figure|total)?\\s*(?:is|=|:)|应为|应是|应该是|应该为|正确(?:金额|数值|值|的)?(?:为|是|应为|:|：)|更正为|改为)\\s*[:：]?\\s*(?:¥|cny|rmb|usd|\\$)?\\s*([-−]?\\d[\\d,，]*(?:\\.\\d+)?)', re.I)


HEDGE = re.compile('\\bor\\b|either|maybe|perhaps|possibly|或者|或|可能|也许', re.I)


MAX_NUMBERS = 3


KEYS = {'document': ['document', 'doc', 'file', 'source', '文件', '单据', '文档'], 'location': ['location', 'loc', 'row', 'line', 'position', 'where', 'field', '位置', '行', '所在位置'], 'issue_type': ['issuetype', 'type', 'issue', 'category', 'errortype', 'kind', '类型', '问题类型', '错误类型'], 'explanation': ['explanation', 'description', 'detail', 'details', 'reason', 'note', 'comment', '说明', '描述', '原因', '解释'], 'corrected': ['correctedvalue', 'correctvalue', 'correction', 'corrected', 'fix', 'expected', 'shouldbe', 'correct', '正确值', '更正值', '修正值', '应为']}


KEY_OF = {alias: k for k, aliases in KEYS.items() for alias in aliases}


def norm(s: str) -> str:
    return re.sub('\\s+', ' ', unicodedata.normalize('NFKC', s).lower()).strip()


def _alias_tail(a: str) -> str:
    if a[-1].isascii() and a[-1].isalnum():
        return '(?![a-z0-9])'
    return '(?!\\d)' if a[-1].isdigit() else ''


_AFTER_FIRST = '(?<![a-z0-9].)'


def _head(a: str) -> str:
    """An alias as a pattern with its leading word boundary."""
    p = re.escape(a[0]) + (_AFTER_FIRST if a[0].isascii() and a[0].isalnum() else '')
    return p + re.escape(a[1:])


def _trie_regex(aliases: list[str]) -> re.Pattern:
    """The alternation _alias_regex would build, as a trie: at each position the engine follows one
    path instead of trying every alias, and deeper (longer) matches are tried before shorter ones, so
    the matches are exactly those of the longest-first alternation."""
    root: dict = {}
    for a in aliases:
        node = root
        for ch in a:
            node = node.setdefault(ch, {})
        node[''] = a

    def build(node: dict) -> str:
        alts = [re.escape(ch) + build(node[ch]) for ch in sorted((k for k in node if k))]
        if '' in node:
            alts.append(_alias_tail(node['']))
        return alts[0] if len(alts) == 1 else '(?:' + '|'.join(alts) + ')'
    top = [re.escape(ch) + (_AFTER_FIRST if ch.isascii() and ch.isalnum() else '') + build(root[ch]) for ch in sorted(root)]
    return re.compile('|'.join(top))


def _alias_regex(aliases: list[str]) -> re.Pattern | None:
    alts = []
    ordered = sorted({norm(a) for a in aliases if a and a.strip()}, key=len, reverse=True)
    if len(ordered) > TRIE_MIN:
        return _trie_regex(ordered)
    for a in ordered:
        alts.append(_head(a) + _alias_tail(a))
    return re.compile('|'.join(alts)) if alts else None


def _field_alias_regex(aliases) -> re.Pattern | None:
    """Like _alias_regex, but "amounts" and "quantities" also name the field."""
    alts = []
    for a in sorted({norm(a) for a in aliases if a and a.strip()}, key=len, reverse=True):
        p = re.escape(a)
        if a[0].isascii() and a[0].isalnum():
            p = '(?<![a-z0-9])' + p
        if a[-1] == 'y' and a.isascii():
            p = p[:-1] + '(?:y|ies)(?![a-z0-9])'
        elif a[-1].isascii() and a[-1].isalnum():
            p += '(?:e?s)?(?![a-z0-9])'
        alts.append(p)
    return re.compile('|'.join(alts)) if alts else None


FIELD_RE = _field_alias_regex([a for en, zh, extra in FIELDS.values() for a in (en, zh, *extra)])


@lru_cache(maxsize=512)
def _field_regex(aliases: tuple[str, ...]) -> re.Pattern | None:
    return _field_alias_regex(aliases)


@dataclass
class Finding:
    document: str = ''
    location: str = ''
    issue_type: str = ''
    explanation: str = ''
    corrected: str = ''
    free: bool = False

    @property
    def text(self) -> str:
        if self.free:
            return self.location
        return ' '.join([self.document, self.location, self.issue_type, self.explanation, self.corrected])


_JSON_START = re.compile('[\\[{](?=\\s*[\\"{\\[\\]}])')


_PY_START = re.compile("[\\[{](?=\\s*\\{?\\s*')")


def _close(text: str, j: int, limit: int=20000) -> int | None:
    """Index just past the bracket matching text[j], skipping quoted strings; None if not closed."""
    depth, quote, k, end = (0, '', j, min(len(text), j + limit))
    while k < end:
        ch = text[k]
        if quote:
            if ch == '\\':
                k += 1
            elif ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif ch in '[{':
            depth += 1
        elif ch in ']}':
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return None


def _json_values(text: str) -> list[tuple]:
    """Every JSON array or object embedded in the text with its span, scanning left to right (tolerates
    prose, code fences and a list cut off mid-way: the complete objects before the cut are kept). Only
    brackets that can start JSON are tried, so LaTeX braces or [links] in long reasoning do not use up
    the attempt budget. If that finds nothing, Python-style literals (single quotes) are tried."""
    dec = json.JSONDecoder()
    out, i, fails = ([], 0, 0)
    for m in _JSON_START.finditer(text):
        j = m.start()
        if j < i:
            continue
        try:
            val, end = dec.raw_decode(text, j)
        except (ValueError, RecursionError):
            fails += 1
            if fails >= MAX_JSON_FAILS:
                break
            continue
        out.append((val, j, end))
        i = end
    if any((isinstance(v, (list, dict)) and v for v, _, _ in out)):
        return out
    i, fails = (0, 0)
    for m in _PY_START.finditer(text):
        j = m.start()
        if j < i:
            continue
        end = _close(text, j)
        try:
            if end is None:
                raise ValueError('not closed')
            val = ast.literal_eval(text[j:end])
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            fails += 1
            if fails >= MAX_PY_FAILS:
                break
            continue
        if isinstance(val, (list, dict)):
            out.append((val, j, end))
            i = end
    return sorted(out, key=lambda x: x[1])


def _flat(v) -> str:
    if isinstance(v, dict):
        return ' '.join((f'{k} {_flat(x)}' for k, x in v.items()))
    if isinstance(v, list):
        return ' '.join((_flat(x) for x in v))
    return '' if v is None else str(v)


def _keyed(obj: dict) -> bool:
    return any((re.sub('[\\s_\\-]+', '', str(k).lower()) in KEY_OF for k in obj))


def _field_text(v) -> str:
    """A finding field as text. A list of several plain values is a list of alternatives and reads as
    "a or b or c", so a hedge such as "corrected_value": ["38,084.22", "33,681.44"] is caught as one
    (grader version 2; version 1 joined them with spaces and took any of them)."""
    if isinstance(v, list):
        plain = [x for x in v if not isinstance(x, (dict, list)) and x is not None and str(x).strip()]
        if len(plain) == len(v) and len({str(x).strip() for x in plain}) > 1:
            return ' or '.join((str(x) for x in plain))
    return _flat(v)


def _as_finding(obj: dict) -> Finding | None:
    """A finding object, or None for an empty object or a verdict dressed up as one."""
    f, rest = (Finding(), [])
    for k, v in obj.items():
        key = KEY_OF.get(re.sub('[\\s_\\-]+', '', str(k).lower()))
        val = _field_text(v)[:2000]
        if key is None:
            rest.append(f'{k}: {val}')
        elif not getattr(f, key):
            setattr(f, key, val)
    if rest:
        f.explanation = (f.explanation + ' ' + ' '.join(rest))[:4000].strip()
    if not (f.document or f.location or f.explanation):
        return None
    if norm(f.issue_type) in NULL_TYPES and (not f.location.strip()) and (not f.corrected.strip()) and (not f.explanation or CLEAN_RE.search(f.explanation)):
        return None
    return f


def _prose_finding(item: str) -> Finding | None:
    """A bullet or paragraph counts when it claims something is wrong and cites something concrete
    (a figure or an ID). Headings such as "Errors found:" do not count."""
    if ERROR_WORDS.search(item) and re.search('\\d', BULLET.sub('', item, count=1)):
        return Finding(item, item, item, item, item, True)
    return None


def _item(x) -> Finding | None:
    if isinstance(x, dict):
        return _as_finding(x) if _keyed(x) else None
    if isinstance(x, str):
        return _prose_finding(x)
    return None


def _bare(text: str, start: int, end: int) -> bool:
    """True when the JSON value at text[start:end] is the only structured thing in the reply, so an
    empty list there is a deliberate answer rather than two brackets inside noise."""
    rest = re.sub('```\\w*', '', text[:start] + text[end:])
    return not re.search('[\\[\\]{}]', rest)


def _inner_list(d: dict, depth: int=0):
    """The findings list inside a wrapper object such as {"findings": [...]} or {"review": {"issues": [...]}}:
    the first list that holds finding objects, else the first list at all (an empty one is a verdict)."""
    first = None
    for x in d.values():
        if isinstance(x, list):
            if any((isinstance(y, dict) and _keyed(y) for y in x)):
                return x
            first = x if first is None else first
    if first is None and depth < 3:
        for x in d.values():
            if isinstance(x, dict) and (not _keyed(x)):
                got = _inner_list(x, depth + 1)
                if got is not None:
                    return got
    return first


def _from_json(text: str, values: list[tuple]) -> tuple[list[Finding], bool]:
    """(findings, explicit "nothing wrong"). The last list that holds findings is the answer (earlier
    ones are usually drafts or examples); failing that, loose objects (a list cut off mid-way)."""
    lists, loose, verdict = ([], [], False)
    for v, start, end in values:
        if isinstance(v, dict):
            if _keyed(v):
                loose.append(v)
                continue
            v = _inner_list(v)
        if isinstance(v, list):
            lists.append(v)
            verdict |= not v and _bare(text, start, end)
    for lst in reversed(lists):
        found = [f for f in map(_item, lst) if f]
        if found:
            return (found, False)
    found = [f for f in map(_item, loose) if f]
    if found:
        return (found, False)
    verdict |= any((isinstance(x, dict) and _keyed(x) and CLEAN_RE.search(_flat(x)) for lst in lists for x in lst))
    verdict |= any((CLEAN_RE.search(_flat(x)) for x in loose))
    return ([], verdict)


def _items(text: str) -> list[str]:
    items, cur = ([], [])
    for line in text.splitlines():
        if not line.strip() or BULLET.match(line):
            if cur:
                items.append(' '.join(cur))
            cur = [line] if line.strip() else []
        else:
            cur.append(line)
    if cur:
        items.append(' '.join(cur))
    return [i.strip() for i in items if i.strip()]


def cap_scale(n_errors: int) -> int:
    """How many times the text, findings and claim caps apply: once up to CAP_ERRORS planted errors (every
    ordinary bundle and every ladder level up to about 13), then one more time per CAP_ERRORS."""
    return max(1, -(-n_errors // CAP_ERRORS))


def _clip(text: str, scale: int=1) -> str:
    if len(text) <= MAX_TEXT * scale:
        return text
    return text[:HEAD_TEXT * scale] + '\n\n' + text[-((MAX_TEXT - HEAD_TEXT) * scale):]


def _parse(text: str, scale: int=1) -> tuple[list[Finding], bool, bool, str, list[tuple]]:
    """parse_reply, plus the clipped text and its JSON values (for the control figure)."""
    text = _clip(text or '', scale)
    values = _json_values(text)
    found, verdict = _from_json(text, values)
    if found:
        return (found[:MAX_FINDINGS * scale], False, True, text, values)
    if verdict:
        return ([], True, True, text, values)
    found = [f for f in map(_prose_finding, _items(text)) if f]
    clean = not found and bool(CLEAN_RE.search(text))
    return (found[:MAX_FINDINGS * scale], clean, bool(found) or clean, text, values)


def _key(k) -> str:
    return re.sub('[\\s_\\-]+', '', str(k).lower())


def _figure_in(v, keys: set[str], depth: int=0):
    """(value, holder) of the last control-figure key in a JSON value, or None."""
    got = None
    if isinstance(v, dict):
        for k, x in v.items():
            if _key(k) in keys and (not isinstance(x, (dict, list))):
                got = (x, v)
            elif depth < 3 and isinstance(x, (dict, list)):
                got = _figure_in(x, keys, depth + 1) or got
    elif isinstance(v, list) and depth < 3:
        for x in v:
            got = _figure_in(x, keys, depth + 1) or got
    return got


def read_figure(text: str, values: list[tuple], names: list[str]) -> tuple[list[float], bool, dict | None]:
    """(figures, hedged, JSON object holding it) of the control figure a ladder reply states under one
    of `names` ("corrected_total", "net cash impact", ...): the last JSON key of that name, else the last
    "name: figure" in prose. More than one distinct figure is a hedge, once remarks such as "(was X)" are
    set aside as in a required fix."""
    keys = {_key(n) for n in names}
    got = None
    for v, _, _ in values:
        got = _figure_in(v, keys) or got
    if got is not None:
        raw, holder = got
        if isinstance(raw, bool) or raw is None:
            return ([], False, holder)
        nums = [float(raw)] if isinstance(raw, (int, float)) else read_fix(str(raw)).nums
        return (nums, len(set(nums)) > 1, holder)
    alts = '|'.join((re.sub('(?:\\\\[\\s_\\-]|[\\s_\\-])+', '[\\\\s_\\\\-]*', re.escape(n)) for n in names))
    ms = list(re.finditer(f'(?:{alts})\\W{{0,3}}?\\s*(?:is|was|of|为|是)?\\s*[:=：]?\\s*([^\\n;；]{{0,60}})', text, re.I))
    if not ms:
        return ([], False, None)
    raw = unicodedata.normalize('NFKC', ms[-1].group(1))
    nums = _numbers(raw)
    return (nums[:1], len(set(nums)) > 1 and bool(HEDGE.search(raw) or FIGURE_ALT.match(raw)), None)


@dataclass
class Mention:
    start: int
    end: int
    specific: bool
    rows: set


class Index:
    """Where everything in a bundle can be cited: document aliases and, per document, row aliases."""

    def __init__(self, docs: list[dict]):
        self.doc_keys = [d['key'] for d in docs]
        self.doc_alias: dict[str, set[str]] = {}
        for d in docs:
            for a in [*d['aliases'], d['name']]:
                self.doc_alias.setdefault(norm(a), set()).add(d['key'])
        self.doc_re = _alias_regex(list(self.doc_alias))
        self.row_alias: dict[str, dict[str, set[str]]] = {}
        self.row_re: dict[str, re.Pattern | None] = {}
        for d in docs:
            table: dict[str, set[str]] = {}
            for row, aliases in d['rows'].items():
                for a in aliases:
                    table.setdefault(norm(a), set()).add(row)
            self.row_alias[d['key']] = table
            self.row_re[d['key']] = _alias_regex(list(table))

    def docs_in(self, text: str) -> set[str]:
        if not self.doc_re or not text:
            return set()
        return {k for m in self.doc_re.finditer(norm(text)) for k in self.doc_alias.get(m.group(0), ())}

    def mentions(self, t: str, docs) -> list[Mention]:
        """Row citations in normalised text t; the same words matched in several documents are one mention.
        Only the first MAX_MENTIONS count: a finding citing hundreds of rows is a hedge either way."""
        found: dict[tuple[int, int], Mention] = {}
        for d in docs:
            rx = self.row_re.get(d)
            if not rx or not t:
                continue
            for m in rx.finditer(t):
                rows = {(d, r) for r in self.row_alias[d].get(m.group(0), ())}
                key = (m.start(), m.end())
                if key in found:
                    found[key].rows |= rows
                else:
                    found[key] = Mention(m.start(), m.end(), any((c.isdigit() for c in m.group(0))), rows)
        return sorted(found.values(), key=lambda m: (m.start, -m.end))[:MAX_MENTIONS]

    def rows_in(self, text: str, docs: set[str]) -> set[tuple[str, str]]:
        return {r for m in self.mentions(norm(text), docs) for r in m.rows}


_INDEXES: dict[str, Index] = {}


INDEX_CACHE = 8


def index_for(docs: list[dict]) -> Index:
    """The Index of a bundle. Small ones are rebuilt each time; a large one (a ladder bundle with tens of
    thousands of aliases, where compiling the alias regexes is most of the grading time) is built once
    and found again by a digest of its documents."""
    if sum((len(d['rows']) for d in docs)) <= TRIE_MIN:
        return Index(docs)
    key = hashlib.sha256(json.dumps(docs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    idx = _INDEXES.pop(key, None) or Index(docs)
    _INDEXES[key] = idx
    while len(_INDEXES) > INDEX_CACHE:
        _INDEXES.pop(next(iter(_INDEXES)))
    return idx


def _groups(ms: list[Mention]) -> tuple[list[set], list[int], list[set]]:
    """Merges mentions of the same row ("line 3", "CC-4478", "cheque 307973" and "CHQ-307973" are one
    citation). Returns (specific row groups, the group of each specific mention, label-only groups).
    A label that names a row already cited by ID adds nothing; one that names several rows (e.g.
    "deposit in transit") never joins two cited rows into one."""
    spec = [m for m in ms if m.specific]
    parent = list(range(len(spec)))

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    reach, reach_k, first_of = (-1, -1, {})
    for a, m in enumerate(spec):
        if m.start < reach:
            parent[root(a)] = root(reach_k)
        for r in m.rows:
            if r in first_of:
                parent[root(a)] = root(first_of[r])
            else:
                first_of[r] = a
        if m.end > reach:
            reach, reach_k = (m.end, a)
    ids: dict[int, int] = {}
    groups: list[set] = []
    of = []
    for k, m in enumerate(spec):
        r = root(k)
        if r not in ids:
            ids[r] = len(groups)
            groups.append(set())
        groups[ids[r]] |= m.rows
        of.append(ids[r])
    labels: list[set] = []
    in_groups, seen = (set().union(*groups), set())
    for m in ms:
        if m.specific or not m.rows or m.rows & in_groups:
            continue
        if frozenset(m.rows) not in seen:
            seen.add(frozenset(m.rows))
            labels.append(set(m.rows))
    return (groups, of, labels)


def _types(text: str) -> set[str]:
    t = norm(text)
    return {k for k, words in TYPE_WORDS.items() if any((w in t for w in words))}


def _numbers(s: str) -> list[float]:
    """Figures in a corrected value, ignoring dates and document IDs such as PAY-7155; (258) is negative."""
    s = re.sub('\\d{4}-\\d{1,2}-\\d{1,2}', ' ', s)
    s = re.sub('\\b(?!(?:cny|usd|rmb)\\d)[a-z]+[-#]?\\d[\\w-]*', ' ', s, flags=re.I)
    out = []
    for m in re.finditer('(\\()?\\s*([-−]?\\d[\\d,，]*(?:\\.\\d+)?)\\s*(\\))?', s):
        try:
            v = float(m.group(2).replace(',', '').replace('，', '').replace('−', '-'))
        except ValueError:
            continue
        out.append(-abs(v) if m.group(1) and m.group(3) else v)
    return out


def _correction(raw: str) -> tuple[list[float], bool]:
    """(figures, hedged) of a corrected value. "23 × 80.60 = 1,853.80" and "1,653.80 → 1,853.80" give the
    figure after the last = or arrow; several figures with "or", or a long list of them, is a hedge."""
    corr = unicodedata.normalize('NFKC', raw)
    for sep in ('→', '->', '=>', '='):
        if sep in corr:
            corr = corr.rsplit(sep, 1)[1]
    nums = _numbers(corr)
    distinct = len(set(nums))
    return (nums, distinct > 1 and bool(HEDGE.search(corr)) or distinct > MAX_NUMBERS)


_NUM = '[-−+]?\\d[\\d,，]*(?:\\.\\d+)?'


_CUR = '(?:¥|￥|cny|rmb|usd|\\$|元)?'


FIX_SEP = re.compile('→|->|=>|=|\\bshould (?:be|read|have been)\\b|\\bcorrect(?:ed)?(?: value| amount| figure)? (?:is|to)\\b|(?<=[\\d%])\\s*\\bto\\b(?=\\s*[-−+]?\\s*(?:¥|￥|cny|rmb|usd|\\$)?\\s*\\d)|应为|应是|应该是|应该为|改为|改成|调整为|更正为|更正成|正确(?:值|金额|数值)?为', re.I)


_DATES = re.compile('\\d{4}-\\d{1,2}-\\d{1,2}|\\d{4}年\\d{1,2}月(?:\\d{1,2}日)?')


REMARK = re.compile('[(（\\[](?=[^()（）\\[\\]]*(?:[^\\d\\s.,，%()（）\\[\\]+\\-−]|\\d%?\\s*[-−+]\\s*\\d))[^()（）\\[\\]]*+[)）\\]]')


_FILL = '(?:\\s*(?:(?:the|an?|amount|figure|value|total|invoiced|billed|shown|stated|of)\\b|金额|数额|的)){0,2}'


ASIDE = re.compile(f'(?:\\b(?:was|were|not|vs|versus|instead of|rather than|shown(?: as)?|currently|previously|from|paid|billed|charged|booked|entered|recorded|listed|stated|claimed|reported)\\b\\.?|原为|原来|原|而非|不是|误为|错为|误作|实付|已付|已支付|开票|列为|记为|列示){_FILL}\\s*[:：]?\\s*{_CUR}\\s*{_NUM}\\s*%?|(?:[×*@]|(?<![a-z])x|\\b(?:at|per|for|times)\\b|按|共|乘以?)\\s*{_CUR}\\s*{_NUM}\\s*%?|(?:\\b(?:line|row|item|no\\.?)\\s*#?|#|第)\\s*\\d+\\s*行?', re.I)


HEDGE_MORE = re.compile('alternativ|otherwise|possibl|probabl|likely|depending|unclear|uncertain|大概|或许|不确定|取决', re.I)


FIGURE_ALT = re.compile(f'\\s*{_CUR}\\s*{_NUM}\\s*{_CUR}\\s*[/|]\\s*{_CUR}\\s*{_NUM}', re.I)


_TOKEN = re.compile('(\\()?\\s*([-−+]?\\d[\\d,，]*(?:\\.\\d+)?)\\s*(\\))?')


_ID = re.compile('\\b(?!(?:cny|usd|rmb)\\d)[a-z]+[-#]?\\d[\\w-]*', re.I)


@lru_cache(maxsize=4096)
def _shown_numbers(shown: str) -> tuple[float, ...]:
    return tuple(_numbers(unicodedata.normalize('NFKC', shown)))


@dataclass
class FixRead:
    """A corrected value read strictly: the figures left once remarks are set aside, the pairs of them
    with nothing but separators between ("1,243.56 / 1,234.56"), and whether hedging words remain."""
    nums: list[float]
    bare_pairs: list[tuple[float, float]]
    hedge_words: bool


def _tokens(s: str) -> tuple[list[float], list[tuple[float, float]]]:
    s = _ID.sub(lambda m: ' ' * len(m.group(0)), s)
    out: list[tuple[float, int, int]] = []
    for m in _TOKEN.finditer(s):
        try:
            v = float(m.group(2).replace(',', '').replace('，', '').replace('−', '-'))
        except ValueError:
            continue
        out.append((-abs(v) if m.group(1) and m.group(3) else v, m.start(), m.end()))
    pairs = [(a[0], b[0]) for a, b in zip(out, out[1:]) if not re.search('[^\\W\\d_]', s[a[2]:b[1]])]
    return ([v for v, _, _ in out], pairs)


def read_fix(raw: str) -> FixRead:
    """The figures a corrected value gives, read after its last "=", arrow or "should be"."""
    parts = [_DATES.sub(' ', x) for x in FIX_SEP.split(unicodedata.normalize('NFKC', raw or ''))]
    corr = next((x for x in reversed(parts) if re.search('\\d', x)), '')
    kept = REMARK.sub(lambda m: m.group(0) if HEDGE.search(m.group(0)) or HEDGE_MORE.search(m.group(0)) else ' ', corr)
    kept = ASIDE.sub(' ', kept)
    nums, pairs = _tokens(kept)
    if not nums:
        nums, pairs = _tokens(corr)
    return FixRead(nums, pairs, bool(HEDGE.search(kept) or HEDGE_MORE.search(kept)))


def fix_verdict(fr: FixRead, e: dict) -> tuple[bool, bool]:
    """(right, hedged) of a strictly read correction against a planted error: right when one of its figures
    is an accepted value; hedged when another figure could be a competing answer (the value as shown, or
    a figure listed next to the answer with only separators between), when hedging words go with more
    than one figure, or when it lists more than MAX_NUMBERS figures."""
    tol = e['tol'] + 1e-09
    ok = lambda n: any((abs(n - v) <= tol for v in e['values']))
    shown = _shown_numbers(str(e.get('shown', '')))
    distinct = len(set(fr.nums))
    rival = any((not ok(n) and any((abs(n - s) <= tol for s in shown)) for n in fr.nums)) or any((not (ok(a) and ok(b)) for a, b in fr.bare_pairs))
    return (any(map(ok, fr.nums)), rival or distinct > MAX_NUMBERS or (fr.hedge_words and distinct > 1))


@dataclass
class Claim:
    """One row a finding points at, with what the finding says about it."""
    own: set
    rows: set
    types: set = field(default_factory=set)
    loc_text: str = ''
    numbers: list[float] = field(default_factory=list)
    hedged: bool = False
    fields_ok: bool = True
    fix: FixRead | None = None
    alt_place: bool = False


def _fields_ok(loc_text: str) -> bool:
    return not FIELD_RE or len({m.group(0) for m in FIELD_RE.finditer(loc_text)}) <= MAX_FIELDS


def _row_claims(groups: list[set], labels: list[set]) -> list[tuple[set, set]]:
    """(own, rows) per claim: one per row cited by ID; labels only become claims when no ID is cited.
    With a single ID, up to MAX_ATTACHED labels ride along ("lines 1-4 / subtotal" may match the
    subtotal); in a list of IDs they are ignored, so a list cannot reach every labelled row for free."""
    if groups:
        ride = set().union(*labels) if len(groups) == 1 and len(labels) <= MAX_ATTACHED else set()
        return [(g, g | ride) for g in groups]
    if labels:
        return [(g, set(g)) for g in labels]
    return [(set(), set())]


def claims_of(f: Finding, idx: Index) -> list[Claim]:
    if f.free:
        return _prose_claims(f, idx)
    docs = idx.docs_in(f.document) or idx.docs_in(f.location) or set(idx.doc_keys)
    ms = []
    for text in (f.location, f.explanation):
        t = norm(text)
        ms = idx.mentions(t, docs) or idx.mentions(t, idx.doc_keys)
        if ms:
            break
    groups, _, labels = _groups(ms)
    types = _types(f.issue_type)
    loc_text = norm(f.location + ' ' + f.issue_type)
    if len(types) > MAX_TYPES_JSON:
        types = set()
        loc_text = norm(f.location)
    nums, hedged = _correction(f.corrected)
    alt = bool(ALT_PLACE.search(f.location) or ALT_PLACE.search(f.document))
    ok, fix = (_fields_ok(loc_text), read_fix(f.corrected))
    return [Claim(own, rows, types, loc_text, nums, hedged, ok, fix, alt) for own, rows in _row_claims(groups, labels)]


ALT_PLACE = re.compile('\\d[^\\n]*?(?:\\s(?:or|either)\\s|\\s?(?:或者|或是|或)\\s?)[^\\n]*?\\d', re.I)


_BOUNDARY = re.compile('[;；。!?！？]|\\.(?=\\s)')


_FILLER = re.compile('\\b(?:the|a|an|and|also|but|then|its|their|in addition)\\b|另外|此外|并且|同时|以及|还有|而且|且|而|[\\W\\d_]', re.I)


def _claimlike(text: str) -> bool:
    return bool(ERROR_WORDS.search(text) or CORRECTION.search(text) or _types(text))


def _opens(t: str, a: int, b: int, idx: Index) -> bool:
    """True when t[a:b] holds nothing but document names, numbering and filler words, i.e. a row
    named at b is the subject of the clause starting at a ("; the subtotal is wrong"), not an aside
    ("it should be at most 36 without approval")."""
    rest = idx.doc_re.sub(' ', t[a:b]) if idx.doc_re else t[a:b]
    return not _FILLER.sub('', rest).strip()


def _prose_claims(f: Finding, idx: Index) -> list[Claim]:
    """A prose item is cut into clauses. A clause that cites rows by ID and reads like a claim (error
    words, a type word or a correction, up to the next clause citing an ID) makes one claim per ID; a
    clause that cites rows only by label makes one claim for the first label when the label opens the
    clause (or the item). Other labels ride along. So "PR-3271 is self-approved, PR-4492 was approved
    after payment" makes two claims, "Line 2 is fine; line 3 is wrong" one, and "line 3 is wrong; this
    makes the total wrong too" one. Prose names documents loosely ("under the policy"), so rows are
    looked up in every document."""
    t = norm(f.location)
    ms = idx.mentions(t, idx.doc_keys)
    groups, of, _ = _groups(ms)
    gid, k = ({}, 0)
    for i, m in enumerate(ms):
        if m.specific:
            gid[i], k = (of[k], k + 1)
    bounds = [0] + [b.end() for b in _BOUNDARY.finditer(t)]
    clause_of = [bisect.bisect_right(bounds, m.start) - 1 for m in ms]
    cited = sorted(set(clause_of))
    with_id = sorted({clause_of[i] for i in gid})
    loose = [i for i, m in enumerate(ms) if not m.specific and m.rows and (not any((m.rows & g for g in groups)))]
    subjects: list[list] = []
    for n, c in enumerate(cited):
        ids = [i for i in gid if clause_of[i] == c]
        if ids:
            nxt = next((x for x in with_id if x > c), None)
            if not _claimlike(t[bounds[c]:bounds[nxt] if nxt is not None else len(t)]):
                continue
            cur = None
            for i in ids:
                if gid[i] != cur:
                    subjects.append([bounds[c] if cur is None else ms[i].start, groups[gid[i]]])
                    cur = gid[i]
            continue
        first = next((i for i in loose if clause_of[i] == c), None)
        if first is None or not (n == 0 or _opens(t, bounds[c], ms[first].start, idx)):
            continue
        upto = bounds[cited[n + 1]] if n + 1 < len(cited) else len(t)
        if _claimlike(t[bounds[c]:upto]):
            subjects.append([bounds[c], set(ms[first].rows)])
    if not subjects and ms:
        first = next((i for i, m in enumerate(ms) if m.specific), loose[0] if loose else None)
        if first is not None:
            subjects = [[0, groups[gid[first]] if ms[first].specific else set(ms[first].rows)]]
    whole_types = _types(t)
    if not subjects:
        return [Claim(set(), set(), whole_types, t)]
    subjects[0][0] = 0
    out = []
    for n, (a, own) in enumerate(subjects):
        b = subjects[n + 1][0] if n + 1 < len(subjects) else len(t)
        seg = t[a:b]
        ride: list[set] = []
        for i in loose:
            if a <= ms[i].start < b and ms[i].rows != own and (ms[i].rows not in ride):
                ride.append(set(ms[i].rows))
        rows = own | set().union(*ride) if len(ride) <= MAX_ATTACHED else set(own)
        types = _types(seg) or whole_types
        if len(types) > MAX_TYPES_FREE:
            types = set()
        m = CORRECTION.search(seg)
        nums, hedged = _correction(m.group(1)) if m else ([], False)
        fix = read_fix(seg[m.start():next((b.end() for b in _BOUNDARY.finditer(seg, m.end())), len(seg))]) if m else FixRead([], [], False)
        out.append(Claim(set(own), rows, types, seg, nums, hedged, _fields_ok(seg), fix))
    return out


def _locs(e: dict) -> set[tuple[str, str]]:
    return {(e['doc'], e['row'])} | {tuple(x) for x in e.get('also', [])}


def _field_named(c: Claim, e: dict) -> bool:
    if not c.fields_ok:
        return False
    rx = _field_regex(tuple(e.get('field_aliases', ())))
    return bool(rx and rx.search(c.loc_text))


def credit(c: Claim, e: dict, require_fix: bool=False) -> float:
    """0 = no match; 1 = hit; 0.5 = hit with a wrong or hedged corrected value (or, when fixes are
    required, with none at all), or with the place given as alternatives. Where fixes are required the value
    is read strictly (fix_verdict)."""
    if not c.rows & _locs(e):
        return 0.0
    if not c.types & set(e['accept']) and (not _field_named(c, e)):
        return 0.0
    if c.alt_place:
        return 0.5
    strict = require_fix and c.fix is not None
    if e.get('values') and (c.fix.nums if strict else c.numbers):
        if strict:
            right, hedged = fix_verdict(c.fix, e)
        else:
            right = any((abs(n - v) <= e['tol'] + 1e-09 for n in c.numbers for v in e['values']))
            hedged = c.hedged
        if hedged or not right:
            return 0.5
    elif require_fix and e.get('values'):
        return 0.5
    return 1.0


def _explained(c: Claim, errors: list[dict], found_rows: set, decoy_rows: set) -> bool:
    """An unmatched claim is neither credited nor penalised when it points at an error that was found, or
    at a figure that is only wrong as a knock-on effect of a planted error. On a row that is also a
    decoy, the knock-on reading needs a compatible issue type, so the decoy still catches a reviewer
    who misreads it."""
    if c.own & found_rows:
        return True
    for e in errors:
        echo = c.own & {tuple(x) for x in e.get('echo', [])}
        if echo and (not echo <= decoy_rows or c.types & set(e['accept'])):
            return True
    return False


def _min_cost_assign(adj: list[list[tuple[int, float]]], n_cols: int) -> list[int]:
    """Minimum-cost assignment of every row to its own column, where row i may only take the columns in
    adj[i] (costs >= 0) and every row has at least one column nobody else can take. Successive shortest
    augmenting paths (Dijkstra on reduced costs, with potentials), so the work follows the edges that
    exist rather than rows x columns: O(rows * edges * log) at worst, and far less when most rows find a
    free column at once. Returns each row's column."""
    n = len(adj)
    u, v = ([0.0] * n, [0.0] * n_cols)
    col_row, row_col = ([-1] * n_cols, [-1] * n)
    for s in range(n):
        dist: dict[int, float] = {}
        via: dict[int, int] = {}
        done: dict[int, float] = {}
        heap: list[tuple[float, int]] = []
        reached = {s: 0.0}
        for j, c in adj[s]:
            d = c - u[s] - v[j]
            if d < dist.get(j, float('inf')):
                dist[j], via[j] = (d, s)
                heapq.heappush(heap, (d, j))
        free = -1
        while heap:
            d, j = heapq.heappop(heap)
            if j in done or d > dist[j]:
                continue
            done[j] = d
            i = col_row[j]
            if i < 0:
                free = j
                break
            reached[i] = d
            for j2, c in adj[i]:
                if j2 in done:
                    continue
                d2 = d + c - u[i] - v[j2]
                if d2 < dist.get(j2, float('inf')):
                    dist[j2], via[j2] = (d2, i)
                    heapq.heappush(heap, (d2, j2))
        D = done[free]
        for i, di in reached.items():
            u[i] += D - di
        for j, dj in done.items():
            v[j] -= D - dj
        j = free
        while j >= 0:
            i = via[j]
            prev = row_col[i]
            col_row[j], row_col[i] = (i, j)
            j = prev if i != s else -1
    return row_col


def _assign(cr: list[list[float]]) -> dict[int, int]:
    """best_matching for many errors: an assignment problem in which every error takes one claim or stays
    unmatched (a private dummy column at cost 1, against 1 - credit + MATCH_EPS for a claim). Each match
    is worth its credit minus MATCH_EPS, so the result has the highest total credit and, among those, the
    fewest matches: the same optimum as the subset DP. Only claims that reach an error are edges, so a
    reply citing hundreds of rows costs little more than one citing the right ones."""
    n_claims, n_err = (len(cr), len(cr[0]))
    adj: list[list[tuple[int, float]]] = [[(n_claims + j, 1.0)] for j in range(n_err)]
    for i, row in enumerate(cr):
        for j, w in enumerate(row):
            if w > 0:
                adj[j].append((i, 1.0 - w + MATCH_EPS))
    cols = _min_cost_assign(adj, n_claims + n_err)
    return {c: j for j, c in enumerate(cols) if c < n_claims}


def best_matching(cr: list[list[float]]) -> tuple[float, dict[int, int]]:
    """Maximum-credit assignment of claims (rows) to errors (columns), each used once. With a handful
    of errors a dynamic programme over subsets of errors is exact and cheap; with more, the same
    optimum comes from an assignment algorithm (50 errors x 400 claims stays well under a second)."""
    n_err = len(cr[0]) if cr else 0
    if n_err > DP_MAX_ERRORS:
        assign = _assign(cr)
        return (sum((cr[i][j] for i, j in assign.items())), assign)
    return _subset_dp(cr)


def _subset_dp(cr: list[list[float]]) -> tuple[float, dict[int, int]]:
    """The exact optimum by a dynamic programme over subsets of errors: highest credit, then fewest matches."""
    n_err = len(cr[0]) if cr else 0
    best: dict[int, tuple[float, dict[int, int]]] = {0: (0.0, {})}
    for i, row in enumerate(cr):
        if not any(row):
            continue
        nxt = dict(best)
        for mask, (val, asg) in best.items():
            for j in range(n_err):
                if row[j] > 0 and (not mask >> j & 1):
                    cand = (val + row[j], {**asg, i: j})
                    key = mask | 1 << j
                    if key not in nxt or cand[0] > nxt[key][0] + 1e-12:
                        nxt[key] = cand
        best = nxt
    return max(best.values(), key=lambda v: (v[0], -len(v[1])))


def _claims(findings: list[Finding], idx: Index, scale: int=1) -> list[Claim]:
    out: list[Claim] = []
    for f in findings:
        out += claims_of(f, idx)
        if len(out) >= MAX_CLAIMS * scale:
            break
    return out[:MAX_CLAIMS * scale]


def score_findings(text: str, meta: dict) -> Grade:
    errors, decoys = (meta['errors'], meta.get('decoys', []))
    scale = cap_scale(len(errors))
    findings, says_clean, usable, clipped, values = _parse(text, scale)
    rules = meta.get('grading') or {}
    fig = rules.get('figure')
    fig_ok = None
    if fig:
        nums, hedged, holder = read_figure(clipped, values, fig['keys'])
        fig_ok = bool(nums) and (not hedged) and (abs(nums[0] - fig['value']) <= fig.get('tol', 0.005) + 1e-09)
        if not findings and isinstance(holder, dict) and any((isinstance(x, list) and (not x) for x in holder.values())):
            says_clean = usable = True
    idx = index_for(meta['docs'])
    claims = _claims(findings, idx, scale)
    strict = bool(rules.get('require_fix'))
    cr = [[credit(c, e, strict) for e in errors] for c in claims]
    total, assign = best_matching(cr) if errors and claims else (0.0, {})
    found_rows = set().union(*(_locs(errors[j]) for j in assign.values())) if assign else set()
    decoy_locs = [{tuple(x) for x in dc['locs']} for dc in decoys]
    decoy_rows = set().union(*decoy_locs)
    false_alarms, decoys_hit = (0, set())
    for i, c in enumerate(claims):
        if i in assign or (c.own and _explained(c, errors, found_rows, decoy_rows)):
            continue
        false_alarms += 1
        decoys_hit |= {k for k, dl in enumerate(decoy_locs) if c.own & dl}
    by_type: dict[str, list[float]] = {}
    hit = [0.0] * len(errors)
    for i, j in assign.items():
        hit[j] = cr[i][j]
    for e, h in zip(errors, hit):
        by_type.setdefault(e['type'], [0.0, 0])
        by_type[e['type']][0] += h
        by_type[e['type']][1] += 1
    fixes = [cr[i][j] for i, j in assign.items() if errors[j].get('values') and (claims[i].fix.nums if strict and claims[i].fix else claims[i].numbers)]
    metrics: dict = {'false_alarms': false_alarms, 'decoy_alarms': len(decoys_hit), 'decoys': [len(decoys_hit), len(decoys)], 'by_type': by_type}
    if fixes:
        metrics['fix_accuracy'] = sum((1 for c in fixes if c == 1.0)) / len(fixes)
    if fig_ok is not None:
        metrics['figure_ok'] = float(fig_ok)
    fa_note = f"{false_alarms} false alarm{('s' if false_alarms != 1 else '')}" + (f' ({len(decoys_hit)} on decoys)' if decoys_hit else '')
    fig_note = '' if fig_ok is None else ' · control figure right' if fig_ok else ' · control figure missing or wrong'
    if not usable:
        del metrics['decoys']
        if not errors:
            metrics['clean_pass'] = 0.0
        else:
            metrics.update(f1=0.0, recall=0.0, hits=0.0)
        return Grade(0.0, 'no findings list or clear verdict found', metrics)
    if not errors:
        metrics['clean_pass'] = float(false_alarms == 0 and fig_ok is not False)
        signed = 0.5 if fig_ok is False else 1.0
        if false_alarms == 0:
            return Grade(signed, 'clean bundle: correctly reported nothing wrong' + fig_note, metrics)
        return Grade(signed / (1 + false_alarms), f'clean bundle: {fa_note}{fig_note}', metrics)
    counted = len(assign) + false_alarms
    precision = total / counted if counted else 0.0
    recall = total / len(errors)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    metrics.update(f1=f1, recall=recall, hits=total)
    if counted:
        metrics['precision'] = precision
    missed = [e['type'] for e, h in zip(errors, hit) if h == 0]
    half = sum((1 for h in hit if h == 0.5))
    detail = f'found {sum((1 for h in hit if h > 0))}/{len(errors)}' + (f" (missed: {', '.join(missed)})" if missed else '') + f' · {fa_note}' + (f" · {half} wrong correction{('s' if half != 1 else '')}" if half else '') + (' · said nothing was wrong' if says_clean and (not findings) else '')
    if fig and fig.get('required'):
        return Grade(f1 if fig_ok else f1 * 0.5, detail + fig_note, metrics)
    return Grade(f1, detail, metrics)


async def grade_findings(text: str, spec: dict, ctx: GradeContext) -> Grade:
    meta = ctx.task.meta if ctx and ctx.task is not None else spec.get('meta', {})
    return score_findings(text if isinstance(text, str) else '', meta)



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
    g = await grade_findings(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
