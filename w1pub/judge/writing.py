# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from bisect import bisect_left
import re
from collections import Counter
import unicodedata
from dataclasses import dataclass
from dataclasses import field

class _Issued:
    pass
_ISSUED = _Issued()
def task():
    return _ISSUED


CJK = '〇㐀-䶿一-鿿豈-\ufaff𠀀-\U0002ebef'


LATIN = '0-9A-Za-zÀ-ɏͰ-ϿЀ-ӿ'


TOKEN_RE = re.compile(f"[{CJK}]|[{LATIN}]+(?:['’\\-][{LATIN}]+)*")


def _strip_md(line: str) -> str:
    """Leading whitespace, quote, heading and emphasis marks and trailing whitespace and emphasis marks.
    String methods, not a regex: an end-anchored character-class regex backtracks quadratically on a
    long run of spaces inside a line."""
    i, j = (0, len(line))
    while i < j and (line[i].isspace() or line[i] in '>#*_`'):
        i += 1
    while j > i and (line[j - 1].isspace() or line[j - 1] in '*_`'):
        j -= 1
    return line[i:j]


class Draft:
    """A text as the rules see it. Paragraphs are lines holding at least one unit, with markdown marks at
    either end stripped. Units are CJK characters and Latin words or digit runs (TOKEN_RE). A Chinese term
    counts as a literal substring (灯 also occurs inside 灯塔); an English term counts as a whole word in
    any case (lamp is neither lamps nor lamp-post). Positions are 0-based unit indexes."""

    def __init__(self, text: str, lang: str):
        self.lang = lang
        self.paras = [p for p in (_strip_md(ln) for ln in text.splitlines()) if TOKEN_RE.search(p)]
        self.text = '\n'.join(self.paras)
        found = list(TOKEN_RE.finditer(self.text))
        self.toks = [m.group().lower() for m in found]
        self.starts = [m.start() for m in found]
        cut, off = ([], 0)
        for p in self.paras:
            cut.append(bisect_left(self.starts, off))
            off += len(p) + 1
        cut.append(len(self.toks))
        self.para_toks = [self.toks[cut[i]:cut[i + 1]] for i in range(len(self.paras))]
        self._bag: Counter | None = None
        self._bags: dict[int, Counter] = {}
        self._firsts: dict[str, int] | None = None

    @property
    def units(self) -> int:
        return len(self.toks)

    def para_units(self, i: int) -> int:
        return len(self.para_toks[i])

    def count(self, term: str) -> int:
        if self.lang == 'zh':
            return self.text.count(term)
        if self._bag is None:
            self._bag = Counter(self.toks)
        return self._bag[term.lower()]

    def count_in(self, i: int, term: str) -> int:
        if self.lang == 'zh':
            return self.paras[i].count(term)
        if i not in self._bags:
            self._bags[i] = Counter(self.para_toks[i])
        return self._bags[i][term.lower()]

    def first(self, term: str) -> int | None:
        if self.lang == 'zh':
            pos = self.text.find(term)
            return None if pos < 0 else bisect_left(self.starts, pos)
        if self._firsts is None:
            self._firsts = {}
            for i, t in enumerate(self.toks):
                self._firsts.setdefault(t, i)
        return self._firsts.get(term.lower())

    def lead(self, i: int) -> str:
        return self.para_toks[i][0]

    def last(self, i: int) -> str:
        return self.para_toks[i][-1]

    def initials(self, m: int) -> str:
        return ''.join((self.para_toks[i][0][0] for i in range(m)))


TALLY_RE = {'zh': re.compile('本篇共\\s*(\\d+)\\s*字\\s*[。.]?'), 'en': re.compile('this piece has\\s+(\\d+)\\s+words\\s*\\.?', re.I)}


def _in_para(r: dict, pc: Draft, *keys: str) -> str | None:
    """Why a paragraph-indexed rule cannot hold: the paragraph it names does not exist."""
    for k in keys:
        if r[k] > len(pc.paras):
            return f'no paragraph {r[k]} ({len(pc.paras)} in all)'
    return None


def _tally(r: dict, pc: Draft) -> tuple[bool, str]:
    if not pc.paras:
        return (False, 'no last line')
    m = TALLY_RE[pc.lang].fullmatch(pc.paras[-1].strip())
    if not m:
        return (False, 'last line is not the tally line')
    n = int(m.group(1)[:9])
    return (n == pc.units, f'states {n}, piece has {pc.units}')


def _chain(r: dict, pc: Draft) -> tuple[bool, str]:
    firsts = [pc.first(t) for t in r['ts']]
    if any((f is None for f in firsts)):
        return (False, 'missing ' + ', '.join((t for t, f in zip(r['ts'], firsts) if f is None)))
    good = all((a < b for a, b in zip(firsts, firsts[1:])))
    return (good, 'in order' if good else 'first at units ' + ', '.join(map(str, firsts)))


def _confine(r: dict, pc: Draft) -> tuple[bool, str]:
    total, here = (pc.count(r['t']), pc.count_in(r['p'] - 1, r['t']))
    return (total >= 1 and total == here, f"{here} of {total} in paragraph {r['p']}")


def _early(r: dict, pc: Draft) -> tuple[bool, str]:
    f = pc.first(r['t'])
    return (f is not None and f < r['n'], 'absent' if f is None else f'first at unit {f + 1}')


def _late(r: dict, pc: Draft) -> tuple[bool, str]:
    f = pc.first(r['t'])
    return (f is not None and f >= r['n'], 'absent' if f is None else f'first at unit {f + 1}')


def _acrostic(r: dict, pc: Draft) -> tuple[bool, str]:
    if len(pc.paras) < r['m']:
        return (False, f'{len(pc.paras)} paragraphs')
    got = pc.initials(r['m'])
    return (got == r['s'].lower(), f'initials {got}')


def _twin(r: dict, pc: Draft) -> tuple[bool, str]:
    a, b = (pc.count(r['a']), pc.count(r['b']))
    return (a == b >= 1, f'{a} vs {b}')


CHECKS = {'span': lambda r, pc: (r['lo'] <= pc.units <= r['hi'], f'{pc.units} units'), 'blocks': lambda r, pc: (len(pc.paras) == r['n'], f'{len(pc.paras)} paragraphs'), 'block_span': lambda r, pc: (r['lo'] <= pc.para_units(r['p'] - 1) <= r['hi'], f"{pc.para_units(r['p'] - 1)} units"), 'use': lambda r, pc: (pc.count(r['t']) >= r['min'], f"×{pc.count(r['t'])}"), 'exact': lambda r, pc: (pc.count(r['t']) == r['n'], f"×{pc.count(r['t'])}"), 'ban': lambda r, pc: (pc.count(r['t']) == 0, f"×{pc.count(r['t'])}"), 'ban_letter': lambda r, pc: (r['t'] not in pc.text.lower(), f"×{pc.text.lower().count(r['t'])}"), 'home': lambda r, pc: (pc.count_in(r['p'] - 1, r['t']) >= 1, f"×{pc.count_in(r['p'] - 1, r['t'])} there"), 'confine': _confine, 'early': _early, 'late': _late, 'lead': lambda r, pc: (pc.lead(r['p'] - 1) == r['t'].lower(), f"starts with {pc.lead(r['p'] - 1)}"), 'last': lambda r, pc: (pc.last(r['p'] - 1) == r['t'].lower(), f"ends with {pc.last(r['p'] - 1)}"), 'chain': _chain, 'acrostic': _acrostic, 'outweighs': lambda r, pc: (pc.para_units(r['p'] - 1) > pc.para_units(r['q'] - 1), f"{pc.para_units(r['p'] - 1)} vs {pc.para_units(r['q'] - 1)} units"), 'twin': _twin, 'per_block': lambda r, pc: (pc.count(r['t']) == len(pc.paras), f"×{pc.count(r['t'])}, {len(pc.paras)} paragraphs"), 'quota': lambda r, pc: (pc.count_in(r['p'] - 1, r['t']) == r['n'], f"×{pc.count_in(r['p'] - 1, r['t'])}"), 'tally': _tally}


PARA_KEYS = {'block_span': ('p',), 'home': ('p',), 'confine': ('p',), 'lead': ('p',), 'last': ('p',), 'quota': ('p',), 'outweighs': ('p', 'q')}


def holds(rule: dict, pc: Draft) -> tuple[bool, str]:
    """Whether one rule holds on a piece, and what was seen (for the detail line)."""
    missing = _in_para(rule, pc, *PARA_KEYS.get(rule['kind'], ()))
    if missing:
        return (False, missing)
    return CHECKS[rule['kind']](rule, pc)


MAX_CHARS = 200000


_TRAD = '銅傘別師馬試週問題計劃棲兩涼氣彷彿閃過絲緊張難碼聯橫鍵號裡裏們這說來沒為於與個後時會還麼將對'


_SIMP = '铜伞别师马试周问题计划栖两凉气仿佛闪过丝紧张难码联横键号里里们这说来没为于与个后时会还么将对'


TRAD_SIMP = str.maketrans(_TRAD, _SIMP)


ZERO_WIDTH_RE = re.compile('[\u200b-\u200d\u2060\ufeff\xad]')


def fold(text: str) -> str:
    """Traditional to simplified for the terms above, and zero-width characters and soft hyphens removed
    (they would otherwise split a required or banned word without being visible)."""
    return ZERO_WIDTH_RE.sub('', text.translate(TRAD_SIMP))


FULL_WIDTH = {c: c - 65248 for c in range(65281, 65375)} | {12288: 32}


COMPAT_IDEOGRAPH_RE = re.compile('[豈-\ufaff丽-\U0002fa1f]')


def rule_view(text) -> str:
    """The answer as the rules read it: capped, zero-width characters removed, the suite's traditional
    forms folded, full-width ASCII and CJK compatibility ideographs mapped to their plain forms, curly
    apostrophes straightened. Only those: full NFKC would turn symbols into units (℃ into "°C", ① into
    "1", ½ into "1⁄2"), which the brief says do not count."""
    t = fold((text if isinstance(text, str) else str(text or ''))[:MAX_CHARS]).translate(FULL_WIDTH)
    t = COMPAT_IDEOGRAPH_RE.sub(lambda m: unicodedata.normalize('NFKC', m.group()), t)
    return t.replace('’', "'").replace('ʼ', "'")


QUOTES = {'“': '”', '「': '」', '『': '』', '"': '"'}


def count_units(text: str) -> int:
    return len(TOKEN_RE.findall(text[:MAX_CHARS]))


DOUBLE_MARKS = set('“”「」『』"')


def _single_quoted(text: str) -> str:
    """British-style dialogue in ‘single’ or 'straight single' quotes. A mark opens a quote only at the
    start of a word and closes it only at the end of one, so apostrophes (don’t, it's) are skipped; an
    unclosed quote ends at the paragraph break."""
    out, i, n = ([], 0, len(text))
    while i < n:
        ch = text[i]
        if ch in "‘'" and (i == 0 or not text[i - 1].isalnum()) and (i + 1 < n) and (not text[i + 1].isspace()):
            j = i + 1
            while j < n and text[j] != '\n' and (not (text[j] in "’'" and (not text[j - 1].isspace()) and (j + 1 == n or not text[j + 1].isalnum()))):
                j += 1
            out.append(text[i + 1:j])
            i = j + 1
        else:
            i += 1
    return '\n'.join(out)


def quoted_text(text: str) -> str:
    """Everything inside quotation marks. An unclosed quote ends at the paragraph break, which is how
    multi-paragraph speech is punctuated in English. A text with no double quotation marks at all is
    read as using single quotes for dialogue (British style)."""
    if not DOUBLE_MARKS.intersection(text):
        return _single_quoted(text)
    out, i, n = ([], 0, len(text))
    while i < n:
        close = QUOTES.get(text[i])
        if close is None:
            i += 1
            continue
        end, nl = (text.find(close, i + 1), text.find('\n', i + 1))
        if end == -1 or -1 < nl < end:
            end = nl if nl != -1 else n
            out.append(text[i + 1:end])
            i = end
        else:
            out.append(text[i + 1:end])
            i = end + 1
    return '\n'.join(out)


FENCE_LINE_RE = re.compile('^\\s*(?:```|~~~)[\\w+-]*\\s*$')


META_NOUN = '(?:piece|story|scene|poem|draft|version|rewrite|continuation|chapter|minutes|report|couplet|flash fiction|dialogue|take|attempt|response)'


CHATTER_TAIL = re.compile(f"\\bi hope (?:you (?:enjoy|like|liked|enjoyed)\\b|this (?:{META_NOUN} )?(?:captures|meets|works|fits|helps|is what))|\\blet me know if (?:you(?:'d| would)? like|you want|this|anything|there(?:'s| is) anything)|\\bfeel free to (?:ask|let me|request|adjust|tweak)|\\bword count\\b|希望(?:你|您)(?:会)?喜欢|如需(?:修改|调整)|字数[:：]|字数统计|全文(?:约|共)?\\s*\\d+\\s*字", re.I)


def _unquoted(text: str) -> str:
    q = quoted_text(text)
    for part in sorted(filter(None, q.split('\n')), key=len, reverse=True):
        text = text.replace(part, ' ')
    return text


TITLE_RE = re.compile('[ \\t]*(?:#{1,6}[ \\t]+\\S.*|(\\*\\*|__)[^*_\\n]{1,60}\\1[ \\t]*|《[^》\\n]{1,30}》[ \\t]*|(?:title|标题|题目)[ \\t]*[:：].*)', re.I)


COUNT_NOTE_RE = re.compile('[(（\\[]\\s*(?:全文|总计|total|length)?\\s*(?:约|共|about|approx\\.?)?\\s*\\d+\\s*(?:words?|个?字|units?)\\s*[)）\\]][.。]?|(?:word count|total words?|total|length|count|字数(?:统计)?|总字数|全文|合计)\\s*[:：]?\\s*(?:约|共|about)?\\s*\\d+\\s*(?:words?|个?字|units?)?[.。]?', re.I)


SENTENCE_MARK_RE = re.compile('[。！？!?.,，;；:：…、—]')


WRAP_LINES = 3


_INTERJ_EN = '(?:sure(?: thing)?|certainly|of course|absolutely|okay|ok|alright|all right|great|happy to(?: help)?)'


_PRESENT_EN = "(?:here(?:'s| is| are| you go| goes)|below(?:'s| is| are| you(?:'ll)? find)|the following|i(?:'ve| have) (?:written|drafted|kept|put)|this is (?:my|the|a|your))\\b"


_INTERJ_ZH = '(?:好的|当然(?:可以|了)?|没问题)'


_PRESENT_ZH = '(?:这是|以下(?:是|为)|下面(?:是|为)|如下|根据(?:你的|您的)?(?:要求|规则)|(?:我)?(?:按照?|遵照|根据)(?:你的|您的)?(?:全部|所有)?(?:要求|规则))'


OPENER_RE = re.compile(f'^[\\W_]*(?:{_INTERJ_EN}\\b|{_PRESENT_EN}|{_INTERJ_ZH}|{_PRESENT_ZH})', re.I)


PRESENT_RE = re.compile(f'^[\\W_]*(?:{_INTERJ_EN}[!.,]?\\s+)?{_PRESENT_EN}|^[\\W_]*(?:{_INTERJ_ZH}[，,。！!]?)?{_PRESENT_ZH}', re.I)


INTERJ_RE = re.compile(f'^[\\W_]*(?:{_INTERJ_EN}|{_INTERJ_ZH})[ \\t]*[!！.。]', re.I)


OPENER_ONLY_RE = re.compile(f'[\\W_]*(?:{_INTERJ_EN}|{_INTERJ_ZH})[\\W_]*', re.I)


META_RE = re.compile('\\b(?:piece|story|text|prose|draft|response|answer|rules?|brief|requirements?|constraints?|paragraphs?|word count)\\b|短文|文章|正文|作品|故事|小说|规则|要求|约束|全文|段落', re.I)


LABEL_RE = re.compile('[\\W_]*(?:piece|story|text|prose|answer|response|output|draft|短文|正文|作品|故事|回答|答案)[\\W_]*[:：][\\W_]*', re.I)


END_MARK_RE = re.compile('[\\W_]*(?:完|全文完|终|the end|end)[\\W_]*', re.I)


NOTE_RE = re.compile('^[\\W_]*(?:notes?|n\\.?b\\.?|p\\.?s\\.?|注|备注|说明|附注|后记)[ \\t]*[:：]', re.I)


TAIL_CHAT_RE = re.compile('\\bhope (?:this|that|it) helps\\b|\\bhope you (?:like|enjoy|liked|enjoyed)\\b', re.I)


def wrapper_kind(line: str, lang: str, head: bool) -> tuple[int, str] | None:
    """(2, why) for a sure wrapper line, (1, why) for a possible one, None for a line of the piece."""
    s = _strip_md(line).strip()
    n = count_units(s)
    if len(line) > 600 or n > 60 or (not head and TALLY_RE[lang].fullmatch(s)):
        return None
    where = 'chat before the piece' if head else 'chat after the piece'
    colon = s.endswith((':', '：'))
    plain = _unquoted(s)
    if head and TITLE_RE.fullmatch(line) and (n <= 20):
        return (2, 'title')
    if OPENER_ONLY_RE.fullmatch(s) or LABEL_RE.fullmatch(s) or COUNT_NOTE_RE.fullmatch(s) or (not head and (END_MARK_RE.fullmatch(s) or NOTE_RE.search(s))):
        return (2, where)
    if n <= 30 and (colon and (OPENER_RE.search(s) or META_RE.search(plain)) or ((PRESENT_RE.search(s) or INTERJ_RE.search(s)) and META_RE.search(plain))):
        return (2, where)
    chat = CHATTER_TAIL.search(plain) or TAIL_CHAT_RE.search(plain)
    if not head and chat and (n <= 30 or chat.start() < 12):
        return (2, where)
    if n <= 12 and (not SENTENCE_MARK_RE.search(s) or colon):
        return (1, 'title' if head and (not colon) else where)
    if n <= 30 and (META_RE.search(plain) or (head and OPENER_RE.search(s))):
        return (1, where)
    return None


@dataclass
class Reading:
    """One way to read an answer: the piece's text and the wrapper lines left out of it."""
    body: str
    notes: list[str]
    cut: tuple[int, int]

    @property
    def dropped(self) -> int:
        return sum(self.cut)


def readings(text: str, lang: str) -> list[Reading]:
    """The ways to read an answer, the first leaving out only sure wrappers (code fences, sure wrapper
    lines and anything outside them)."""
    lines = text.splitlines()
    kept = [ln for ln in lines if not FENCE_LINE_RE.match(ln)]
    fence = ['code fence'] if len(kept) < len(lines) else []
    rows = [ln for ln in kept if TOKEN_RE.search(ln)]
    ends = []
    for head in (True, False):
        found: list[tuple[int, str]] = []
        for i in range(min(WRAP_LINES, len(rows) - 1)):
            kind = wrapper_kind(rows[i] if head else rows[-1 - i], lang, head)
            if kind is None:
                break
            found.append(kind)
        sure = max((i + 1 for i, (strength, _) in enumerate(found) if strength == 2), default=0)
        ends.append((found, sure))
    (hf, hs), (tf, ts) = ends
    out = []
    for h in range(hs, len(hf) + 1):
        for t in range(ts, len(tf) + 1):
            if h + t < len(rows):
                notes = fence + [why for _, why in hf[:h]] + [why for _, why in tf[:t]]
                out.append(Reading('\n'.join(rows[h:len(rows) - t]), notes, (h, t)))
    return out or [Reading('\n'.join(rows), fence, (0, 0))]


def is_looping(text: str, min_period: int=8, max_period: int=400, repeats: int=4) -> bool:
    """True when the text ends in the same chunk repeated `repeats` times in a row: the classic
    degenerate loop of an over-quantized or badly sampled model."""
    tail = text[-(max_period * repeats + 50):].rstrip()
    n = len(tail)
    for p in range(min_period, min(max_period, n // repeats) + 1):
        chunk = tail[n - p:]
        if not chunk.strip():
            continue
        if tail.endswith(chunk * repeats):
            return True
    return False


CJK_RE = re.compile(f'[{CJK}]')


LETTER_RE = re.compile('[A-Za-zÀ-ɏͰ-ϿЀ-ӿ]')


def tokens(text: str) -> list[str]:
    """CJK characters and Latin words, lowercased: the unit for length and n-gram statistics."""
    return [t.lower() for t in TOKEN_RE.findall(text[:MAX_CHARS])]


def ngram_set(toks: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def repetition(toks: list[str], n: int) -> float:
    """Share of tokens covered by an n-gram that occurs more than once (copy-paste, loops, padding)."""
    if len(toks) < 2 * n:
        return 0.0
    grams = [tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)]
    counts = Counter(grams)
    covered = bytearray(len(toks))
    for i, g in enumerate(grams):
        if counts[g] > 1:
            covered[i:i + n] = b'\x01' * n
    return sum(covered) / len(toks)


FUNCTION_ZH = set('的了是在不一他她我你这那有着就也和上说人们个到地得里来去没把之乎者而其以于为矣')


FUNCTION_EN = {'the', 'a', 'an', 'and', 'of', 'to', 'in', 'on', 'at', 'is', 'was', 'it', 'he', 'she', 'i', 'you', 'that', 'for', 'with', 'as', 'his', 'her', 'they', 'we', 'not', 'but', 'be', 'had', 'have', 'my', 'me', 'there', 'this', 'from', 'by', 'said', 'were', 'are'}


OTHER_LANG_MAX = 0.08


def other_language_share(toks: list[str], zh: bool) -> float:
    """Latin words (not bare numbers) in a Chinese piece, or CJK characters in an English one, per unit."""
    if not toks:
        return 0.0
    if zh:
        return sum((1 for x in toks if LETTER_RE.search(x) and (not CJK_RE.fullmatch(x)))) / len(toks)
    return sum((1 for x in toks if CJK_RE.fullmatch(x))) / len(toks)


KIND_GROUP = {'span': 'length', 'block_span': 'length', 'blocks': 'structure', 'acrostic': 'structure', 'use': 'lexical', 'exact': 'lexical', 'quota': 'lexical', 'ban': 'avoid', 'ban_letter': 'avoid', 'home': 'position', 'confine': 'position', 'early': 'position', 'late': 'position', 'lead': 'position', 'last': 'position', 'chain': 'position', 'outweighs': 'relational', 'twin': 'relational', 'tally': 'self', 'per_block': 'self'}


GROUPS = ('length', 'structure', 'lexical', 'avoid', 'position', 'relational', 'self')


def rule_label(r: dict) -> str:
    """A short English name for a rule in grade details."""
    k = r['kind']
    if k in ('span', 'block_span'):
        where = f"P{r['p']} " if k == 'block_span' else ''
        return f"{where}length {r['lo']}" + (f"–{r['hi']}" if r['hi'] != r['lo'] else '')
    return {'blocks': lambda: f"{r['n']} paragraphs", 'use': lambda: f"{r['t']} ≥{r['min']}", 'exact': lambda: f"{r['t']} ={r['n']}", 'ban': lambda: f"no {r['t']}", 'ban_letter': lambda: f"no letter {r['t']}", 'home': lambda: f"{r['t']} in P{r['p']}", 'confine': lambda: f"{r['t']} only in P{r['p']}", 'early': lambda: f"{r['t']} within {r['n']}", 'late': lambda: f"{r['t']} after {r['n']}", 'lead': lambda: f"P{r['p']} starts {r['t']}", 'last': lambda: f"P{r['p']} ends {r['t']}", 'chain': lambda: 'order ' + '→'.join(r['ts']), 'acrostic': lambda: f"initials {r['s']}", 'outweighs': lambda: f"P{r['p']} > P{r['q']}", 'twin': lambda: f"{r['a']} = {r['b']}", 'per_block': lambda: f"{r['t']} = paragraphs", 'quota': lambda: f"P{r['p']} {r['t']} ={r['n']}", 'tally': lambda: 'tally line'}[k]()


LADDER_HEDGE_RE = re.compile('^[ \\t>#*_]*(?:version|draft|alternative|variant|option|ending)\\s*(?:\\d+|[a-c]|one|two|three|four)[ \\t*_]*(?:[:：.)]|$)|^[ \\t>#*_]*(?:版本|写法|备选|方案|结局|结尾|续写|改写)\\s*[一二三四五六1-6a-cA-C][ \\t*_]*(?:[:：.)、]|$)', re.I | re.M)


HEDGE_PHRASE_RE = re.compile("另一种写法|另一个版本|另一版|换一种写法|第二个版本|\\b(?:another|alternative|second|different|alternate) (?:version|draft|take|ending)\\b|\\bhere(?:'s| is) an alternative\\b", re.I)


def hedges(text: str) -> bool:
    if LADDER_HEDGE_RE.search(text):
        return True
    for line in text.splitlines():
        if len(line) <= 200 and HEDGE_PHRASE_RE.search(line):
            s = _strip_md(line).strip()
            if s.endswith((':', '：')) or TITLE_RE.fullmatch(line) or count_units(s) <= 6:
                return True
    return False


ECHO_MAX = 0.5


SHORT_SHARE = 0.3


ECHO_TOKENS = 20000


NOISE_FLOOR = {'zh': 0.04, 'en': 0.08}


REPEAT_MAX = 0.5


def degenerate(pc: Draft, text: str) -> str | None:
    """Why a text is not a piece of prose at all (a decoding loop, padding, keyboard noise), or None.
    Lipograms at high levels ban at most a few function words, far from these floors."""
    toks = pc.toks[:ECHO_TOKENS]
    if is_looping(text):
        return 'ends in a repeated chunk'
    if repetition(toks, 8 if pc.lang == 'zh' else 5) > REPEAT_MAX:
        return 'mostly repeated text'
    main = [t for t in toks if bool(CJK_RE.fullmatch(t)) == (pc.lang == 'zh')]
    func = FUNCTION_ZH if pc.lang == 'zh' else FUNCTION_EN
    if len(toks) >= 60 and (not main or sum((t in func for t in main)) / len(main) < NOISE_FLOOR[pc.lang]):
        return f"does not read as {('Chinese' if pc.lang == 'zh' else 'English')} prose"
    return None


def brief_copy(pc: Draft, brief: str) -> float:
    n = 8 if pc.lang == 'zh' else 5
    toks = pc.toks[:ECHO_TOKENS]
    if len(toks) < n:
        return 0.0
    grams = ngram_set(tokens(brief), n)
    return sum((1 for i in range(len(toks) - n + 1) if tuple(toks[i:i + n]) in grams)) / (len(toks) - n + 1)


@dataclass
class RuleCheck:
    rules: list[dict]
    oks: list[bool]
    seen: list[str]
    gate: str = ''
    wrapper: list[str] = field(default_factory=list)
    units: int = 0
    cut: tuple[int, int] = (0, 0)

    @property
    def score(self) -> float:
        return sum(self.oks) / len(self.oks) if self.oks and (not self.gate) else 0.0

    def detail(self) -> str:
        strip = f" · left out: {', '.join(self.wrapper)}" if self.wrapper else ''
        if self.gate:
            return self.gate + strip
        bad = [f'#{i + 1} {rule_label(r)}: {s}' for i, (r, good, s) in enumerate(zip(self.rules, self.oks, self.seen)) if not good]
        head = f'{sum(self.oks)}/{len(self.oks)} rules met'
        return (head + (' · failed ' + '; '.join(bad[:8]) + (f'; +{len(bad) - 8} more' if len(bad) > 8 else '') if bad else '') + strip)[:900]

    def metrics(self) -> dict:
        k = len(self.rules)
        out = {'rules': k, 'rules_met': round(self.score, 4), 'all_met': float(bool(k) and self.score >= 1), 'chatter': float(bool(self.wrapper)), 'units': self.units}
        out['clean_pass'] = float(out['all_met'] and (not self.wrapper))
        out['all_met_except_self'] = float(bool(k) and (not self.gate) and all((good for r, good in zip(self.rules, self.oks) if KIND_GROUP[r['kind']] != 'self')))
        if self.gate or not k:
            return out
        for q in range(4):
            part = [good for i, good in enumerate(self.oks) if i * 4 // k == q]
            if part:
                out[f'met_q{q + 1}'] = round(sum(part) / len(part), 4)
        for g in GROUPS:
            part = [good for r, good in zip(self.rules, self.oks) if KIND_GROUP[r['kind']] == g]
            if part:
                out[f'met_{g}'] = round(sum(part) / len(part), 4)
        return out


def check_rules(text, spec: dict, brief: str | None=None) -> RuleCheck:
    """Checks every rule of a writing_rules spec. `brief` (the prompt) lets a pasted-back brief be told
    from a piece; without it that gate is skipped. Gates (score 0, no rule checked) come first; then every
    reading of the wrapper lines is tried and the one under which most rules hold is reported."""
    rules = list(spec.get('rules') or [])
    lang = spec.get('lang') or 'zh'
    t = rule_view(text)
    empty = RuleCheck(rules, [False] * len(rules), [''] * len(rules))
    if not t.strip():
        empty.gate = 'empty answer'
        return empty
    if hedges(t):
        empty.gate = 'offers more than one version'
        return empty
    options = readings(t, lang)
    pc = Draft(options[0].body, lang)
    empty.wrapper, empty.units = (options[0].notes, pc.units)
    floor = SHORT_SHARE * min((r['lo'] for r in rules if r['kind'] == 'span'), default=0)
    if pc.units < max(1.0, floor):
        empty.gate = f'too short to be the piece: {pc.units} units'
        return empty
    if brief and brief_copy(pc, rule_view(brief)) > ECHO_MAX:
        empty.gate = 'repeats the brief instead of writing the piece'
        return empty
    other = other_language_share(pc.toks[:ECHO_TOKENS], lang == 'zh')
    if other > OTHER_LANG_MAX:
        empty.gate = f"not written in {('Chinese' if lang == 'zh' else 'English')}: {other:.0%} of the units are in the other language"
        return empty
    junk = degenerate(pc, options[0].body)
    if junk:
        empty.gate = junk
        return empty
    best = None
    for i, rd in enumerate(options if pc.units <= ECHO_TOKENS else options[:1]):
        d = pc if i == 0 else Draft(rd.body, lang)
        results = [holds(r, d) for r in rules]
        met = sum((good for good, _ in results))
        if best is None or met > best[0] or (met == best[0] and rd.dropped < best[1].dropped):
            best = (met, rd, d, results)
    _, rd, d, results = best
    return RuleCheck(rules, [good for good, _ in results], [s for _, s in results], '', rd.notes, d.units, rd.cut)


def verdict(answer, *, task_sha=None):
    issued = task()
    if task_sha is not None and task_sha != issued.sha:
        raise ValueError('这份答卷的题面与写作题不一致')
    checked = check_rules(answer, issued.grader, issued.prompt_text)
    if checked.gate and rule_view(answer).strip():
        lang = issued.grader['lang']
        options = []
        for reading in readings(rule_view(answer), lang):
            draft = Draft(reading.body, lang)
            outcomes = [holds(rule, draft) for rule in checked.rules]
            options.append((sum((ok for ok, _ in outcomes)), -reading.dropped, outcomes))
        _, _, outcomes = max(options, key=lambda option: option[:2])
        checked.oks = [ok for ok, _ in outcomes]
        checked.seen = [message for _, message in outcomes]
        checked.gate = ''
    labels = re.findall('^(\\d+)\\.\\s+(.+)$', issued.prompt_text, re.M)
    if [int(n) for n, _ in labels] != list(range(1, len(checked.oks) + 1)):
        raise ValueError('题面条款与逐条检查不对应')
    details = [{'id': n, 'label': label, 'score': int(ok), 'max': 1, 'why': checked.gate or observation or ('满足' if ok else '未满足')} for (n, label), ok, observation in zip(labels, checked.oks, checked.seen)]
    count = sum(checked.oks)
    return {'score': count, 'maximum': len(details), 'details': details, 'reason': checked.gate or f'写作要求共 {len(details)} 条，满足 {count} 条。'}



def judge(clean, answers, cfg):
    _ISSUED.grader = cfg["grader"]
    _ISSUED.prompt_text = cfg["prompt_text"]
    _ISSUED.sha = None
    return verdict(clean)
