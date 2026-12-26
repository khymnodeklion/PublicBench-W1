# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。



MOVES = {'U': (0, -1), 'D': (0, 1), 'L': (-1, 0), 'R': (1, 0)}


PALLETS = 'ABC'


def _step(cell, direction, sign=1):
    x, y = MOVES[direction]
    return (cell[0] + sign * x, cell[1] + sign * y)


def _floor(grid):
    return frozenset(((x, y) for y, row in enumerate(grid) for x, tile in enumerate(row) if tile != '#'))


def _reach(floor, boxes, start):
    seen = {start}
    todo = [start]
    while todo:
        p = todo.pop()
        for d in MOVES:
            q = _step(p, d)
            if q in floor and q not in boxes and (q not in seen):
                seen.add(q)
                todo.append(q)
    return seen


def execute(board, raw):
    boxes = [tuple(c) for c in board['boxes']]
    robot = tuple(board['forklift'])
    goals = [tuple(g) for g in board['goals']]
    floor = _floor(board['grid'])
    steps = raw.split() if isinstance(raw, str) else []
    history, failure = ([], None)
    for i, token in enumerate(steps[:80], 1):
        if len(token) != 2 or token[0] not in PALLETS or token[1] not in MOVES:
            failure = {'step': i, 'token': token, 'reason': '没有这条推货指令。'}
            break
        j = PALLETS.index(token[0])
        old = boxes[j]
        dest, stand = (_step(old, token[1]), _step(old, token[1], -1))
        obstacle = None
        if dest not in floor or dest in boxes:
            obstacle = '前方有墙或另一件货。'
        elif stand not in _reach(floor, boxes, robot):
            obstacle = '叉车走不到货物背后。'
        if obstacle:
            failure = {'step': i, 'token': token, 'destination': list(dest), 'stand': list(stand), 'reason': obstacle}
            break
        boxes[j], robot = (dest, old)
        history.append({'step': i, 'token': token, 'forklift': list(robot), 'boxes': [list(c) for c in boxes]})
    if failure is None and len(steps) > 80:
        failure = {'step': 81, 'reason': '超过每单 80 步。'}
    if not isinstance(raw, str):
        failure = {'reason': '未提交推货单文本。'}
    arrived = [p for p, pos, g in zip(PALLETS, boxes, goals) if pos == g]
    complete = len(arrived) == len(PALLETS) and failure is None
    timely = complete and len(history) <= board['budget']
    return {'score': len(arrived) + 2 * int(complete) + int(timely), 'max_score': 6, 'arrived': arrived, 'complete': complete, 'within_budget': timely, 'pushes': len(history), 'failure': failure, 'trace': history}


def score(task, answer):
    plans = answer.get('plans')
    plans = plans if isinstance(plans, dict) else {}
    rows = [{'id': key, **execute(board, plans.get(key))} for key, board in task['data']['boards'].items()]
    return {'score': sum((r['score'] for r in rows)), 'max_score': 18, 'items': rows}



def judge(clean, answers, cfg):
    from . import as_json
    result = score(cfg["task"], as_json(clean))
    details = [dict(label=x["id"], score=x["score"], max=x["max_score"],
                    reason=x.get("failure"), pushes=x.get("pushes")) for x in result["items"]]
    return dict(score=result["score"], maximum=result["max_score"], details=details,
                reason="、".join(x["label"] for x in details if x["score"] < x["max"]))
