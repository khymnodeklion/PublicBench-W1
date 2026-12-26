# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import json
import xml.etree.ElementTree as ET


def extract(text, kind):
    if kind == 'text' or not isinstance(text, str):
        return (text, False)
    fences = re.findall('^`{3}[^\\n]*\\n(.*?)^`{3}[ \\t]*$', text, re.M | re.S)
    if kind == 'code':
        return (fences[0], True) if len(fences) == 1 else (text, False)
    if kind not in ('tool', 'json'):
        raise ValueError('未知的答案格式')
    if len(fences) == 1:
        try:
            value = json.loads(fences[0])
        except ValueError:
            return (text, False)
        if kind == 'json' and isinstance(value, (dict, list)):
            return (fences[0].strip(), True)
    if kind == 'tool':
        calls = re.findall('<invoke\\b[^>]*>.*?</invoke>', text, re.S)
        if calls:
            if len(calls) != 1:
                return (text, False)
            try:
                node = ET.fromstring(calls[0])
                name = node.attrib['name']
                args = json.loads(node.find("parameter[@name='arguments']").text)
                named = node.find("parameter[@name='tool']")
                if not isinstance(args, dict) or (named is not None and named.text != name):
                    return (text, False)
                return (json.dumps({'tool': name, 'arguments': args}, ensure_ascii=False), True)
            except (ET.ParseError, KeyError, AttributeError, TypeError, ValueError):
                return (text, False)
    decoder = json.JSONDecoder()
    found = []
    pos = 0
    while (match := re.search('[\\[{]', text[pos:])):
        start = pos + match.start()
        try:
            obj, end = decoder.raw_decode(text, start)
        except ValueError:
            return (text, False)
        if kind == 'json' or (isinstance(obj, dict) and ('tool' in obj and isinstance(obj.get('arguments'), dict) or 'final' in obj)):
            found.append(text[start:end])
        pos = end
    if len(found) == 1 and found[0] != text.strip():
        return (found[0], True)
    return (text, False)


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError('答卷键名重复')
    return d


def as_json(text):

    def reject(_):
        raise ValueError('非有限数')
    try:
        obj = json.loads(text, object_pairs_hook=unique, parse_constant=reject)
        dump(obj)
    except (ValueError, RecursionError, OverflowError):
        return None
    return obj if isinstance(obj, dict) else None


def one_object(text):
    if '```' in text:
        stripped = re.sub('^```[^\\n]*\\n(.*?)^```[ \\t]*$', '\\1', text, flags=re.M | re.S)
        if stripped != text:
            body, _ = extract(stripped, 'json')
            if as_json(body) is None:
                return (text, False)
    return extract(text, 'json')


