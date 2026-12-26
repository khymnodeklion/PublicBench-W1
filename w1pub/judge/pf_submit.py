# 本文件由出包脚本从考场判卷代码中抽出，只含判卷用到的部分；出题和求解程序不在包里。
import re
import copy
from pathlib import PurePosixPath
from . import pf_submit_tasks as tasks


class InputError(ValueError):
    pass


MAX_BYTES = 2 * 1024 * 1024


def _bounded(value, limit=MAX_BYTES):
    if len(tasks.canonical(value)) > limit:
        raise InputError('作品接口数据超出大小限制。')
    return copy.deepcopy(value)


def submission(raw):
    tasks.object_fields(raw, ('files',))
    files = raw['files']
    if not isinstance(files, dict) or not 1 <= len(files) <= 32:
        raise InputError('作品文件包须包含 1–32 个文本文件。')
    names = set()
    for name, content in files.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 200 or '\\' in name or (':' in name) or ('\x00' in name):
            raise InputError('作品文件名须为规范的相对路径。')
        path = PurePosixPath(name)
        parts = name.split('/')
        if path.is_absolute() or any((p in ('', '.', '..') or p.endswith(('.', ' ')) or re.search('[\\x00-\\x1f<>\\"|?*]', p) or re.fullmatch('(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\\..*)?', p) for p in parts)):
            raise InputError('作品文件路径包含非法或保留名称。')
        folded = name.casefold()
        if folded in names:
            raise InputError('作品文件名不能重复或仅大小写不同。')
        names.add(folded)
        if not isinstance(content, str) or len(content.encode('utf-8', errors='surrogatepass')) > 1024 * 1024:
            raise InputError('作品文件须为至多 1 MiB 的 UTF-8 文本。')
    if any((any((n.startswith(other + '/') for other in names if n != other)) for n in names)):
        raise InputError('作品文件路径不能同时作为目录。')
    return _bounded(raw)


