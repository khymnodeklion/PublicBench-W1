# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
from fractions import Fraction
import json, re

def _nonfinite(x): raise ValueError("nonfinite number")
def _integer(x):
    if len(x)>80: raise ValueError("integer too long")
    return int(x)
def _decimal(x):
    if len(x)>80: raise ValueError("number too long")
    parts=re.split("[eE]",x)
    if len(parts)>1 and abs(int(parts[1]))>12: raise ValueError("exponent out of range")
    return Fraction(x)
class _Pairs(list):
    """先保留重复键，只对最后的作答对象进行有效性判断。"""

class _IntToken(str): pass
class _DecimalToken(str): pass
class _ConstToken(str): pass

_MAX_RESPONSE_CHARS=1_000_000  # 仅保护解析过程，正式用量由考场设置。
_START=re.compile(r"""\{\s*(?:"|}|(?:'[^'\r\n]{1,120}'|[\w$-]+)\s*:)|\[\s*(?=[\[\]{"\-0-9]|true\b|false\b|null\b)""")
_FINAL_HINT=re.compile(r'(?i)(?:^|[;；。!?！？ \t])(?:最终答案|答案|ANSWER)\s*[:：]\s*(?P<object>\{)')

_JSON_FENCE=re.compile(r"^[ \t]*\x60{3,}[ \t]*json[ \t]*\r?\n(.*?)^[ \t]*\x60{3,}[ \t]*(?:\r?\n|$)",re.IGNORECASE|re.MULTILINE|re.DOTALL)

def _bracket_ends(body):
    """即使内容写坏了，也不能把内层对象当成另一份答卷。"""
    closing={"}":"{","]":"["}
    stack=[]; ends={}; quoted=False; escaped=False
    for i,c in enumerate(body):
        if quoted:
            if escaped: escaped=False
            elif c=="\\": escaped=True
            elif c=='"' or c in "\r\n": quoted=False
            continue
        if c=='"' and stack: quoted=True
        elif c in "{[": stack.append((c,i))
        elif c in closing:
            if stack and stack[-1][0]==closing[c]:
                _,start=stack.pop()
                ends[start]=i+1
            elif stack:
                stack.clear()
    return ends

def _ensure_valid_members(root):
    # 忽略的字段也不能藏重复键或非有限值。
    work=[root]
    while work:
        item=work.pop()
        if isinstance(item,_Pairs):
            names=set()
            for name,value in item:
                if name in names:raise ValueError("duplicate key")
                names.add(name)
                work.append(value)
        elif isinstance(item,list):
            work.extend(item)
        elif isinstance(item,_ConstToken):
            _nonfinite(item)

def _to_value(item):
    if isinstance(item,_Pairs): return {k:_to_value(v) for k,v in item}
    if isinstance(item,list): return [_to_value(v) for v in item]
    if isinstance(item,_IntToken): return _integer(item)
    if isinstance(item,_DecimalToken): return _decimal(item)
    return item

def parse(text, fields=None):
    if not isinstance(text,str) or len(text)>_MAX_RESPONSE_CHARS or not text.strip():
        return None,False
    allowed=None if fields is None else frozenset(fields)
    loose=json.JSONDecoder(object_pairs_hook=_Pairs,parse_int=_IntToken,parse_float=_DecimalToken,parse_constant=_ConstToken)
    malformed=False
    for fence in _JSON_FENCE.finditer(text):
        try:
            loose.decode(fence.group(1).strip())
        except (ValueError,OverflowError,RecursionError):
            malformed=True
    obj_count=0; eligible=None; cursor=0; balanced=None
    while (candidate:=_START.search(text,cursor)) is not None:
        i=candidate.start()
        try:
            value,end=loose.raw_decode(text,i)
        except (ValueError,OverflowError,RecursionError):
            malformed=True
            if balanced is None:
                balanced=_bracket_ends(text)
            if i in balanced:
                cursor=balanced[i]
            else:
                # 保留未闭合的草稿后面明确标出的末答。
                linebreak=text.find("\n",i)
                end=len(text) if linebreak<0 else linebreak
                marker=_FINAL_HINT.search(text,i+1,end)
                cursor=marker.start("object") if marker else (end if linebreak<0 else end+1)
            continue
        cursor=end
        if not isinstance(value,_Pairs):
            continue
        obj_count+=1
        eligible=value
    if eligible is None:
        return None,False
    try:
        _ensure_valid_members(eligible)
        obj={k:_to_value(v) for k,v in eligible if allowed is None or k in allowed}
    except (ValueError,OverflowError,RecursionError):
        # 末答无效时不能捡回之前的答案。
        return None,False
    unknown=any(allowed is not None and k not in allowed for k,_ in eligible)
    plain = re.sub(r"^\s*ANSWER\s*:\s*", "", text, count=1, flags=re.IGNORECASE).strip()
    try:
        loose.decode(plain)
    except (ValueError, OverflowError, RecursionError):
        malformed=True
    return obj, not malformed and obj_count==1 and not unknown
def num(v):
    if type(v) in (int,Fraction): return Fraction(v)
    if isinstance(v,str) and len(v)<=80 and re.fullmatch(r'[+-]?\d+(?:\.\d+)?[Ee][+-]?\d+',v.strip()):
        try:
            return _decimal(v.strip())
        except ValueError:
            return None
    if isinstance(v,str) and len(v)<=100 and re.fullmatch(r'[+-]?\d+(?:\.\d+)?(?:\s*/\s*[+-]?\d+)?',v.strip()):
        try:
            raw=re.sub(r'\s','',v)
            if "/" in raw:
                a,b=map(int,raw.split("/"));return Fraction(a,b)
            return Fraction(raw)
        except (ValueError,ZeroDivisionError): pass
    return None
def same(v,w):
    if type(w) is int: return num(v)==w
    if isinstance(w,list): return isinstance(v,list) and len(v)==len(w) and all(same(a,b) for a,b in zip(v,w))
    if isinstance(w,dict): return isinstance(v,dict) and v.keys()==w.keys() and all(same(v[k],w[k]) for k in w)
    return type(v) is type(w) and v==w
