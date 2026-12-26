# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import json
import re
from pathlib import Path as _P
HERE = _P(__file__).resolve().parent / 'drivers' / 'c_sql'

from . import _box as isolation
import json as _json
SQL_SOURCE = 'import json, sqlite3, sys\nMAX_STEPS = 2000000\nMAX_ROWS = 500\ndef _norm(v):\n    if isinstance(v, float) and v.is_integer():\n        return int(v)\n    return v\n\ndef canon(rows):\n    """行的先后不计分：统一排序后比较。"""\n    return sorted(([_norm(x) for x in row] for row in rows), key=lambda row: json.dumps(row, ensure_ascii=False))\n\ndef run_sql(script: str, sql: str):\n    """在内存库里只读运行一条查询。返回 (rows, error)。"""\n    con = sqlite3.connect(":memory:")\n    try:\n        con.executescript(script)\n        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}\n\n        def guard(action, *_):\n            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY\n        con.set_authorizer(guard)\n        steps = [0]\n\n        def tick():\n            steps[0] += 1\n            return 1 if steps[0] > MAX_STEPS // 1000 else 0\n        con.set_progress_handler(tick, 1000)\n        cur = con.execute(sql)\n        rows = cur.fetchmany(MAX_ROWS + 1)\n        if len(rows) > MAX_ROWS:\n            return None, "结果行数太多"\n        if any(not isinstance(v, (int, float, str, type(None))) for row in rows for v in row):\n            return None, "结果里有不支持的数据类型（比如二进制），只能是数字、文本或空值"\n        return canon(rows), None\n    except (sqlite3.Error, sqlite3.Warning, ValueError, OverflowError, MemoryError, RecursionError) as e:\n        return None, type(e).__name__ + ": " + str(e)[:200]\n    finally:\n        con.close()\n\nprint(json.dumps(run_sql(*json.load(sys.stdin))))'
def run_sql(script, sql):
    # 和考场一样：建库脚本和查询放进断网的 Python 容器里跑，标准答案留在这边。
    result = isolation.run(isolation.PYTHON, ["python", "-IB", "-c", SQL_SOURCE], isolation.encode([script, sql]))
    if result.returncode:
        raise isolation.IsolationError(f"SQL 隔离验收退出码 {result.returncode}")
    rows, error = _json.loads(result.stdout)
    if not ((isinstance(rows, list) and error is None) or (rows is None and isinstance(error, str))):
        raise isolation.IsolationError("SQL 隔离验收回执不完整")
    return rows, error


TRAP_NAMES = {'cancel': '取消订单', 'refund': '退款', 'null': '区域为空', 'tz': '时区换月', 'dup': '重复导入'}


def extract_sql(text: str):
    """取最后一个 ```sql 代码块；没有就取最后一个代码块；再没有就看 JSON 里的 sql 字段；最后整段以 SELECT/WITH 开头也收。
    返回 (sql, clean)。clean 只看有没有按要求交一个 sql 代码块，不影响分数。"""
    if not isinstance(text, str) or not text.strip() or len(text) > 60000:
        return (None, False)
    blocks = re.findall('```[ \\t]*([A-Za-z]*)[ \\t]*\\n(.*?)```', text, re.S)
    sql_blocks = [b for lang, b in blocks if lang.lower() == 'sql']
    if sql_blocks:
        return (sql_blocks[-1].strip().rstrip(';').strip(), len(sql_blocks) == 1)
    if blocks:
        return (blocks[-1][1].strip().rstrip(';').strip(), False)
    for m in reversed(list(re.finditer('\\{[^{}]*\\"sql\\"\\s*:', text))):
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[m.start():])
            if isinstance(obj, dict) and isinstance(obj.get('sql'), str):
                return (obj['sql'].strip().rstrip(';').strip(), False)
        except ValueError:
            continue
    body = text.strip()
    if re.match('(?is)^(select|with)\\b', body):
        return (body.rstrip(';').strip(), False)
    return (None, False)


def grade(text: str, spec: dict):
    sql, clean = extract_sql(text)
    if sql is None:
        return (0.0, '没有找到 SQL。', False, {})
    total = sum((d['weight'] for d in spec['dbs']))
    got, failed, errors = (0, [], [])
    passed = {}
    for d in spec['dbs']:
        rows, err = run_sql(d['script'], sql)
        ok = err is None and rows == d['expect']
        passed[d['name']] = ok
        if ok:
            got += d['weight']
        else:
            failed.append('全坑数据' if d['name'] == 'full' else f"「{TRAP_NAMES[d['name']]}」那份数据")
            if err:
                errors.append(err)
    if not failed:
        detail = '所有隐藏数据库上结果都对。'
    else:
        detail = '结果不对的：' + '、'.join(failed) + '。'
        if errors:
            detail += ' 运行出错：' + errors[0]
    if not clean:
        detail += ' 另标格式问题（没有按要求只交一个 sql 代码块），不扣分。'
    return (got / total, detail, clean, passed)



from functools import partial as _partial

def judge(clean, answers, cfg):
    options = {} if True else {"driver": _partial(run_driver, in_hall=True)}
    score, why, _clean, _ = grade(clean, cfg["spec"], **options)
    return dict(score=score * 100, reason=why)
