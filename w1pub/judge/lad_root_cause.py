# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from dataclasses import field
from dataclasses import dataclass
from typing import Any
import re
import unicodedata
import math
import functools
import json
import ast
from decimal import InvalidOperation
from decimal import Decimal
from . import content as C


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


FAULT_TYPES = ['wrong_fx_date', 'stale_cache', 'timezone_shift', 'stage_reordered', 'join_fanout', 'double_discount', 'integer_truncation', 'unit_mixup']


SYNONYMS = {'wrong_fx_date': ['fxdate', 'ratedate', 'wrongdate', '汇率日期', '错误日期', '日期错'], 'stale_cache': ['stale', 'cache', '缓存'], 'timezone_shift': ['timezone', 'tzshift', 'utcoffset', '时区'], 'stage_reordered': ['reorder', 'wrongorder', 'outoforder', 'executionorder', 'stageorder', '顺序'], 'join_fanout': ['fanout', 'cartesian', 'joinduplicat', 'duplicatejoin', '扇出', '笛卡尔', '关联重复'], 'double_discount': ['doublediscount', 'discounttwice', 'discountappliedtwice', '重复折扣', '两次折扣', '折扣两次', '双重折扣', '重复打折'], 'integer_truncation': ['truncat', 'integerdivision', 'intdivision', 'floordivision', '截断', '整除', '取整'], 'unit_mixup': ['unitmix', 'wrongunit', 'unitconfusion', 'unitscale', 'minorunit', '单位']}


DEFAULT_WEIGHTS = {'stage': 0.4, 'type': 0.3, 'value': 0.3}


MAX_CHARS = 200000


MAX_NEST = 4


TOP_KEYS = {'rootcausestage', 'rootcausestages', 'rootcauses', 'rootcause', 'faulttype', 'faulttypes', 'correctedfinalvalue', 'correctedvalue'}


_SEP = '[\\s*_\\"\'`]*[:：=|][\\s*_\\"\'`|]*([^\\n]+)'


LABELS = {'stage': [re.compile('(?:root[\\s_-]*causes?[\\s_-]*stages?|根因(?:阶段|环节))' + _SEP, re.I), re.compile('(?:root[\\s_-]*causes?|根因)' + _SEP, re.I)], 'type': [re.compile('(?:(?:fault|root[\\s_-]*cause)[\\s_-]*(?:types?|labels?)|故障类型|错误类型|故障标签)' + _SEP, re.I)], 'value': [re.compile('(?:corrected[\\s_-]*(?:final[\\s_-]*)?(?:value|figure|amount|settle[\\s_-]*cny)|(?:修正|修复|更正|纠正)后的?(?:最终)?(?:值|数值|结果|金额|结算额))' + _SEP, re.I), re.compile('(?:(?:correct|fixed)[\\s_-]*(?:final[\\s_-]*)?(?:value|figure|amount|settle[\\s_-]*cny)|正确的?(?:值|数值|金额|结算额))' + _SEP, re.I)]}


NUM_RE = re.compile('-?\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?|-?\\d+(?:\\.\\d+)?')


DATE_RE = re.compile('\\d{4}-\\d{1,2}-\\d{1,2}')


PCT_RE = re.compile('-?\\d+(?:\\.\\d+)?\\s*[%％]')


STAGE_REF = re.compile('(?:\\b[sS]|\\bstages?\\s*#?\\s*|阶段\\s*|第\\s*)(\\d{1,3})(?![\\d.%％])', re.I)


STAGE_RANGE = re.compile('(?:\\b[sS]|\\bstages?\\s*|第\\s*)(\\d{1,3})(?:[-–—~～]|\\.\\.|\\s*(?:\\bto\\b|\\bthrough\\b|至|到)\\s*)(?:[sS]|stages?\\s*|第\\s*)?(\\d{1,3})(?![\\d.%％])', re.I)


BARE_NUM = re.compile('(?<![\\d.A-Za-z])(\\d{1,3})(?![\\d.%％A-Za-z])')


NAME_RUN = re.compile('[A-Za-z0-9_]+(?:\\.[A-Za-z0-9_]+)*')


LABEL_SPLIT = re.compile('[,，、;；\\n|]|\\s(?:and|or|then)\\s|和|以及|或者?|(?:^|\\s)\\(?\\d{1,2}[.)）](?=\\s)', re.I)


ANSWER_HINT = re.compile('root|fault|correct|根因|故障|修正|修复', re.I)


def _norm(s: str) -> str:
    return re.sub('[\\s_\\-./]+', '', unicodedata.normalize('NFKC', s).lower())


def _norm_key(k) -> str:
    return re.sub('[^a-z]', '', str(k).lower())


def _balanced(text: str, start: int, limit: int=20000) -> str | None:
    """The {...} block starting at `start` (quotes respected), or None if it does not close within `limit`."""
    depth, quote, escaped = (0, None, False)
    for i in range(start, min(len(text), start + limit)):
        ch = text[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in '"\'':
            quote = ch
        elif ch in '{[':
            depth += 1
        elif ch in '}]':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _loose_object(text: str, start: int):
    """Near-JSON that models often write: trailing commas, // comments, or a Python dict with single quotes."""
    chunk = _balanced(text, start)
    if chunk is None or not ANSWER_HINT.search(chunk):
        return (None, start)
    fixed = re.sub(',\\s*([}\\]])', '\\1', re.sub('(?m)^\\s*//[^\\n]*$|(?<=[,{\\[])\\s*//[^\\n]*', '', chunk))
    for attempt in (lambda: json.loads(fixed), lambda: ast.literal_eval(chunk)):
        try:
            return (attempt(), start + len(chunk))
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            continue
    return (None, start)


def _json_answer(text: str) -> tuple[int, int, dict] | None:
    """(start, end, keys normalised) of the last JSON object in the reply that carries an answer key."""
    dec = json.JSONDecoder()
    found: list[tuple[int, int, dict]] = []
    for m in list(re.finditer('\\{', text))[-80:]:
        try:
            obj, end = dec.raw_decode(text, m.start())
        except (ValueError, RecursionError):
            obj, end = _loose_object(text, m.start())
        if isinstance(obj, dict):
            norm = {_norm_key(k): v for k, v in obj.items()}
            if TOP_KEYS & set(norm):
                found.append((m.start(), end, norm))
    outer = [f for f in found if not any((o[0] < f[0] and f[1] <= o[1] for o in found))]
    return outer[-1] if outer else None


def _free_text_answer(text: str) -> dict:
    out = {}
    for part, patterns in LABELS.items():
        for rx in patterns:
            hits = rx.findall(text)
            if hits:
                out[part] = hits[-1].strip()
                break
    return out


@functools.lru_cache(maxsize=32)
def _name_index(keys: tuple[str, ...]) -> tuple[dict[str, int], int]:
    """Stage number by lower-cased stage name, and the most dot-joined words a name has."""
    idx: dict[str, int] = {}
    for i, k in enumerate(keys, 1):
        idx.setdefault(k.lower(), i)
    return (idx, max((k.count('.') + 1 for k in keys), default=1))


def _named_stages(s: str, keys: list[str]) -> tuple[str, list[tuple[int, int]]]:
    """The text with stage names blanked out (same length), and (position, stage number) of each name. A name is
    matched whole and longest first within a run of dot-joined words ("heron.join_sku" is one name, not the word
    "join_sku"), with one dict lookup per word, so a hedge listing hundreds of names against a 256-stage plan
    still grades in milliseconds."""
    idx, width = _name_index(tuple(keys))
    hits, spans = ([], [])
    for m in NAME_RUN.finditer(s):
        parts = m.group().split('.')
        starts = [m.start()]
        for p in parts[:-1]:
            starts.append(starts[-1] + len(p) + 1)
        i = 0
        while i < len(parts):
            for j in range(min(len(parts), i + width), i, -1):
                n = idx.get('.'.join(parts[i:j]).lower())
                if n:
                    hits.append((starts[i], n))
                    spans.append((starts[i], starts[j - 1] + len(parts[j - 1])))
                    i = j
                    break
            else:
                i += 1
    if spans:
        chars = list(s)
        for a, b in spans:
            chars[a:b] = ' ' * (b - a)
        s = ''.join(chars)
    return (s, hits)


def _stage_claims(v, keys: list[str], depth: int=0) -> list[int]:
    """Distinct stage numbers named in a field, in the order the text names them; anything unrecognisable counts
    as one wrong claim (0)."""
    if isinstance(v, bool) or v is None:
        return []
    if depth > MAX_NEST and isinstance(v, (list, dict)):
        return [0]
    if isinstance(v, (int, float)):
        return [int(v)] if isinstance(v, int) or (math.isfinite(v) and v == int(v)) else [0]
    if isinstance(v, dict):
        return _stage_claims(next((x for k, x in v.items() if 'stage' in _norm_key(k)), None), keys, depth + 1)
    if isinstance(v, list):
        out = []
        for x in v[:64]:
            out += [c for c in _stage_claims(x, keys, depth + 1) if c not in out]
        return out
    s = PCT_RE.sub(' ', DATE_RE.sub(' ', unicodedata.normalize('NFKC', str(v)[:2000])))
    s, found = _named_stages(s, keys)
    valid = lambda n: n if 1 <= n <= len(keys) else 0

    def expand(m: re.Match) -> str:
        a, b = sorted((int(m.group(1)), int(m.group(2))))
        nums = range(a, b + 1) if valid(a) and valid(b) and (b - a < 64) else (valid(a), valid(b))
        found.extend(((m.start(), n) for n in nums))
        return ' ' * (m.end() - m.start())
    s = STAGE_RANGE.sub(expand, s)
    found += [(m.start(), valid(int(m.group(1)))) for m in STAGE_REF.finditer(s)]
    if not found:
        found = [(m.start(), valid(int(m.group(1)))) for m in BARE_NUM.finditer(s)]
    out, seen = ([], set())
    for _, c in sorted(found, key=lambda x: x[0]):
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out or ([0] if s.strip() else [])


def _type_claims(v, depth: int=0, labels: list[str]=FAULT_TYPES) -> list[str]:
    """Canonical labels named in a field; an entry naming no known label counts as one wrong claim ("?").
    `labels` is the taxonomy the task listed (ladder tasks from L6 list 14)."""
    if v is None or isinstance(v, bool):
        return []
    if depth > MAX_NEST and isinstance(v, (list, dict)):
        return ['?']
    if isinstance(v, list):
        out = []
        for x in v[:64]:
            out += [c for c in _type_claims(x, depth + 1, labels) if c not in out or c == '?']
        return out
    if isinstance(v, dict):
        return _type_claims(next((x for k, x in v.items() if 'type' in _norm_key(k)), None), depth + 1, labels)
    s = _norm(str(v)[:2000])
    if not s:
        return []
    exact = [t for t in labels if _norm(t) in s]
    if exact:
        return exact
    loose = [t for t in labels if any((syn in s for syn in SYNONYMS[t]))]
    return loose or ['?']


def _label_sequence(v, labels: list[str], depth: int=0) -> list[str]:
    """Labels in the order an answer names them, repeats kept, to pair with a parallel list of stages. List items
    and the pieces of a string (split at commas, "and", line breaks, numbering) are read in order, labels within a
    piece by position, and a piece that names no label is skipped; a field that names none counts as one wrong
    claim ("?"). Within a piece a label counts once, however often its words recur."""
    if v is None or isinstance(v, bool):
        return []
    if depth > MAX_NEST and isinstance(v, (list, dict)):
        return ['?']
    if isinstance(v, list):
        return [t for x in v[:64] for t in _label_sequence(x, labels, depth + 1) or ['?']][:64]
    if isinstance(v, dict):
        return _label_sequence(next((x for k, x in v.items() if 'type' in _norm_key(k)), None), labels, depth + 1)
    out = []
    for piece in LABEL_SPLIT.split(str(v)[:2000]):
        s = _norm(piece)
        hits = {t: s.find(_norm(t)) for t in labels if _norm(t) in s}
        if not hits:
            hits = {t: min((s.find(x) for x in SYNONYMS[t] if x in s)) for t in labels if any((x in s for x in SYNONYMS[t]))}
        out += sorted(hits, key=hits.get)
    return out[:64] or (['?'] if _norm(str(v)) else [])


def _value_claim(v) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(v)) if math.isfinite(v) else None
    if isinstance(v, list) and len(v) == 1 and (not isinstance(v[0], (list, dict))):
        return _value_claim(v[0])
    if not isinstance(v, str):
        return None
    s = unicodedata.normalize('NFKC', v[:500])
    s = PCT_RE.sub(' ', STAGE_REF.sub(' ', DATE_RE.sub(' ', s)))
    nums = {n.replace(',', '') for n in NUM_RE.findall(s)}
    if len(nums) != 1:
        return None
    try:
        return Decimal(nums.pop())
    except InvalidOperation:
        return None


@dataclass
class Assessment:
    stage: float = 0.0
    type: float = 0.0
    value: float = 0.0
    located: list[bool] = field(default_factory=list)
    symptom: list[bool] = field(default_factory=list)
    type_ok: list[bool] = field(default_factory=list)
    detail: str = ''
    loo: float | None = None
    claims: int = 0
    decoy_blamed: float | None = None


def _assign(weights: list[list[float]]) -> list[int | None]:
    """Maximum-weight assignment of rows (faults) to distinct columns (claims), each row to at most one column.

    Hungarian method with potentials over the rows plus one zero-weight dummy column per row (a fault may stay
    unmatched): O(rows^2 x columns), so a hedge with 64 claims and 8 faults costs a few thousand steps."""
    n = len(weights)
    if not n:
        return []
    m = len(weights[0])
    cols = m + n
    cost = [[0.0] * (cols + 1)] + [[0.0] + [-x for x in row] + [0.0] * n for row in weights]
    u, v = ([0.0] * (n + 1), [0.0] * (cols + 1))
    p, way = ([0] * (cols + 1), [0] * (cols + 1))
    for i in range(1, n + 1):
        p[0], j0 = (i, 0)
        minv, used = ([math.inf] * (cols + 1), [False] * (cols + 1))
        while True:
            used[j0] = True
            i0, delta, j1 = (p[j0], math.inf, 0)
            for j in range(1, cols + 1):
                if not used[j]:
                    cur = cost[i0][j] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = (cur, j0)
                    if minv[j] < delta:
                        delta, j1 = (minv[j], j)
            for j in range(cols + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    out: list[int | None] = [None] * n
    for j in range(1, m + 1):
        if p[j]:
            out[p[j] - 1] = j - 1
    return out


def _best_assignment(faults: list[dict], claims: list, credit) -> tuple[float, tuple]:
    """Pairs each fault with at most one distinct claim so that the summed credit is highest (see _assign; this
    replaced a brute force over permutations that took 18 s on a 24-claim hedge with five faults)."""
    cands = list(dict.fromkeys(claims))[:max(24, 3 * len(faults))]
    w = [[credit(f, c) for c in cands] for f in faults]
    cols = _assign(w) if cands else [None] * len(faults)
    pick = tuple((cands[j] if j is not None and w[i][j] > 0 else None for i, j in enumerate(cols)))
    return (sum((w[i][j] for i, j in enumerate(cols) if j is not None)), pick)


def _collapse_joint(stages: list[int], faults: list[dict]) -> list[int]:
    """Both stages of a two-stage fault (a reorder) named together are one claim, not a hedge.

    Only applies when the answer then names no more stages than there are faults, so a list of every stage
    gains nothing from it."""
    out = list(stages)
    for f in faults:
        for group in f.get('joint') or ([f['accept']] if f.get('type') == 'stage_reordered' else []):
            inside = [c for c in out if c in group]
            if len(inside) > 1:
                out = [c for c in out if c not in group or c == inside[0]]
    return out if len(out) <= len(faults) else list(stages)


def assess(text: str, g: dict) -> Assessment:
    """Scores a reply against the truth in the grader spec; never raises on model text."""
    if g.get('paired'):
        return assess_paired(text, g)
    text = text if isinstance(text, str) else str(text)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS // 4] + '\n' + text[-(MAX_CHARS * 3 // 4):]
    faults, keys = (g['faults'], list(g.get('stage_keys', [])))
    nf = len(faults)
    a = Assessment(located=[False] * nf, symptom=[False] * nf, type_ok=[False] * nf)
    found = _json_answer(text)
    stage_v = type_v = value_v = None
    source, rest = ('none', text)
    if found is not None:
        start, end, obj = found
        nested = next((obj[k] for k in ('rootcauses', 'rootcause') if isinstance(obj.get(k), (list, dict))), None)
        stage_v = next((obj[k] for k in ('rootcausestage', 'rootcausestages', 'rootcause') if obj.get(k) is not None), nested)
        type_v = next((obj[k] for k in ('faulttype', 'faulttypes') if obj.get(k) is not None), nested)
        value_v = next((obj[k] for k in ('correctedfinalvalue', 'correctedvalue') if obj.get(k) is not None), None)
        source, rest = ('json', text[:start] + '\n' + text[end:])
    if stage_v is None or type_v is None or value_v is None:
        ft = _free_text_answer(rest)
        if ft and source == 'none':
            source = 'text'
        stage_v = ft.get('stage') if stage_v is None else stage_v
        type_v = ft.get('type') if type_v is None else type_v
        value_v = ft.get('value') if value_v is None else value_v
    stages = _collapse_joint(_stage_claims(stage_v, keys)[:64], faults)
    types = _type_claims(type_v)[:64]
    value = _value_claim(value_v)

    def stage_credit(f: dict, c) -> float:
        return 1.0 if c in f['accept'] else 0.5 if c in f['partial'] else 0.0

    def type_credit(f: dict, c) -> float:
        return float(c in f.get('types', [f['type']]))
    stage_total, stage_pick = _best_assignment(faults, stages, stage_credit)
    a.stage = stage_total / max(nf, len(stages)) if stages else 0.0
    type_total, type_pick = _best_assignment(faults, types, type_credit)
    a.type = type_total / max(nf, len(types)) if types else 0.0
    for i, f in enumerate(faults):
        a.located[i] = stage_pick[i] in f['accept'] and len(stages) <= nf
        a.symptom[i] = stage_pick[i] in f['partial'] and len(stages) <= nf
        a.type_ok[i] = type_credit(f, type_pick[i]) == 1.0 and len(types) <= nf
    want_types = [f['type'] for f in faults]
    want, tol = (Decimal(g['value']), Decimal(g['tolerance']))
    a.value = float(value is not None and abs(value - want) <= tol)
    got = 'none' if value is None else str(value)
    a.detail = f"{source}: stages {stages or '-'} vs {[f['accept'] for f in faults]} -> {a.stage:.2f}; types {types or '-'} vs {want_types} -> {a.type:.2f}; value {got[:24]} vs {want} (±{tol}) -> {a.value:.0f}"
    return a


LADDER_WEIGHTS = {'stage': 0.4, 'type': 0.3, 'value': 0.3, 'loo': 0.3}


def _entry_parts(x) -> tuple:
    """(stage field, type field, only-this-fixed field) of one root_causes entry."""
    if isinstance(x, dict):
        norm = [(_norm_key(k), v) for k, v in list(x.items())[:32]]
        pick = lambda test: next((v for k, v in norm if test(k)), None)
        return (pick(lambda k: 'stage' in k), pick(lambda k: 'type' in k or k in ('fault', 'label')), pick(lambda k: 'only' in k or 'alone' in k))
    if isinstance(x, (list, tuple)) and 2 <= len(x) <= 3 and (not any((isinstance(y, (list, dict)) for y in x))):
        return (x[0], x[1], x[2] if len(x) == 3 else None)
    return (x, x, None)


def _zip_claims(sv, tv, keys: list[str], labels: list[str], faults: list[dict]) -> tuple[list[tuple], int]:
    """Parallel stage and label lists (or labelled free text, or comma strings) paired up in order of mention. With
    no label field, labels are read from the stage field ("S3 timezone_shift, S5 wrong_fx_date")."""
    stages = _collapse_joint(_stage_claims(sv, keys)[:64], faults) if sv is not None else []
    tv = sv if tv is None and isinstance(sv, str) else tv
    types = _label_sequence(tv, labels) if tv is not None else []
    n = max(len(stages), len(types))
    return ([(stages[i] if i < len(stages) else None, types[i] if i < len(types) else None, None) for i in range(n)], n)


def _paired_claims(text: str, keys: list[str], labels: list[str], faults: list[dict]):
    """Entries, number of entries, corrected-value field and source of a ladder answer. The preferred shape is
    {"root_causes": [{"stage", "fault_type", "value_if_only_this_fixed"}, ...], "corrected_final_value"}; parallel
    root_cause_stage / fault_type lists and labelled free text are paired in order."""
    found = _json_answer(text)
    entries, count, value_v, source, rest = (None, 0, None, 'none', text)
    if found is not None:
        start, end, obj = found
        source, rest = ('json', text[:start] + '\n' + text[end:])
        rc = next((obj[k] for k in ('rootcauses', 'rootcause') if obj.get(k) is not None), None)
        if isinstance(rc, dict):
            rc = [rc]
        if isinstance(rc, list):
            entries, count = ([_entry_parts(x) for x in rc[:64]], len(rc))
        else:
            sv = next((obj[k] for k in ('rootcausestage', 'rootcausestages') if obj.get(k) is not None), rc)
            tv = next((obj[k] for k in ('faulttype', 'faulttypes') if obj.get(k) is not None), None)
            if sv is not None or tv is not None:
                entries, count = _zip_claims(sv, tv, keys, labels, faults)
        value_v = next((obj[k] for k in ('correctedfinalvalue', 'correctedvalue') if obj.get(k) is not None), None)
    if entries is None or value_v is None:
        ft = _free_text_answer(rest)
        if entries is None and ('stage' in ft or 'type' in ft):
            entries, count = _zip_claims(ft.get('stage'), ft.get('type'), keys, labels, faults)
        if value_v is None:
            value_v = ft.get('value')
        if ft and source == 'none':
            source = 'text'
    return (entries or [], count, value_v, source)


def assess_paired(text: str, g: dict) -> Assessment:
    """Ladder grading: every entry names one stage and one label, and entries are matched to faults as pairs.

    Matching is a maximum-weight assignment (stage, label and only-this-fixed credit), and every part is divided
    by max(faults, entries), so an extra entry costs as much as a missing one and listing every stage or label
    earns almost nothing. An entry that names several stages or labels is a hedge and earns nothing for that part."""
    text = text if isinstance(text, str) else str(text)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS // 4] + '\n' + text[-(MAX_CHARS * 3 // 4):]
    faults, keys = (g['faults'], list(g.get('stage_keys', [])))
    labels = list(g.get('labels') or FAULT_TYPES)
    nf, ask_loo = (len(faults), bool(g.get('loo')))
    a = Assessment(located=[False] * nf, symptom=[False] * nf, type_ok=[False] * nf)
    raw, count, value_v, source = _paired_claims(text, keys, labels, faults)
    entries = []
    for sv, tv, lv in raw:
        stages = _collapse_joint(_stage_claims(sv, keys)[:64], faults) if sv is not None else []
        types = list(dict.fromkeys(_type_claims(tv, labels=labels)[:64])) if tv is not None else []
        entries.append((stages[0] if len(stages) == 1 else -1 if stages else None, types[0] if len(types) == 1 else '?' if types else None, _value_claim(lv) if ask_loo and lv is not None else None))
    tol = Decimal(g['tolerance'])

    def parts(f: dict, e: tuple) -> tuple[float, float, float]:
        st, ty, lo = e
        return (1.0 if st in f['accept'] else 0.5 if st in f['partial'] else 0.0, float(ty in f.get('types', [f['type']])), float(lo is not None and abs(lo - Decimal(f['loo'])) <= tol))
    w = {**LADDER_WEIGHTS, **(g.get('weights') or {})}
    credit = [[parts(f, e) for e in entries] for f in faults]
    pick = _assign([[w['stage'] * c[0] + w['type'] * c[1] + w['loo'] * c[2] for c in row] for row in credit]) if entries else [None] * nf
    tot = [0.0, 0.0, 0.0]
    for i, j in enumerate(pick):
        if j is None:
            continue
        c = credit[i][j]
        tot = [x + y for x, y in zip(tot, c)]
        a.located[i], a.symptom[i], a.type_ok[i] = (c[0] == 1.0 and count <= nf, c[0] == 0.5 and count <= nf, c[1] == 1.0 and count <= nf)
    denom = max(nf, count)
    a.stage, a.type = (tot[0] / denom, tot[1] / denom)
    a.loo = tot[2] / denom if ask_loo else None
    a.claims = count
    value = _value_claim(value_v)
    want = Decimal(g['value'])
    a.value = float(value is not None and abs(value - want) <= tol)
    decoys = set(g.get('decoys') or [])
    a.decoy_blamed = float(any((e[0] in decoys for e in entries))) if decoys else None
    got = 'none' if value is None else str(value)
    shown = [(e[0], e[1]) for e in entries[:8]]
    a.detail = f"{source}: {count} entries {shown}{(' ...' if count > 8 else '')} vs {[(f['accept'], f['type']) for f in faults]} -> stage {a.stage:.2f}, type {a.type:.2f}" + (f', only-this-fixed {a.loo:.2f}' if ask_loo else '') + f'; value {got[:24]} vs {want} (±{tol}) -> {a.value:.0f}'
    return a


async def grade_root_cause(text: str, g: dict, ctx: GradeContext | None=None) -> Grade:
    """Weighted score of root-cause stage, fault type and corrected figure; see assess()."""
    a = assess(text, g)
    if g.get('paired'):
        w = {**LADDER_WEIGHTS, **(g.get('weights') or {})}
        parts = {'stage': a.stage, 'type': a.type, 'value': a.value, **({'loo': a.loo} if a.loo is not None else {})}
        solved = float(all((v == 1.0 for v in parts.values())))
        score = 1.0 if solved else sum((w[k] * v for k, v in parts.items())) / sum((w[k] for k in parts))
        metrics = {'stage': a.stage, 'fault_type': a.type, 'corrected_value': a.value, 'solved': solved, 'count_right': float(a.claims == len(g['faults'])), 'claims': float(a.claims)}
        if a.loo is not None:
            metrics['loo_value'] = a.loo
        if a.decoy_blamed is not None:
            metrics['decoy_blamed'] = a.decoy_blamed
        return Grade(score, a.detail, metrics)
    w = {**DEFAULT_WEIGHTS, **(g.get('weights') or {})}
    score = (w['stage'] * a.stage + w['type'] * a.type + w['value'] * a.value) / sum(w.values())
    solved = float(a.stage == 1.0 and a.type == 1.0 and (a.value == 1.0))
    return Grade(score, a.detail, {'stage': a.stage, 'fault_type': a.type, 'corrected_value': a.value, 'solved': solved})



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
    g = await grade_root_cause(clean, cfg["g"], GradeContext(task=task, transcript=msgs))
    return dict(score=g.score * 100, reason=g.detail, metrics=g.metrics)
