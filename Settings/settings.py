# -*- coding: utf-8 -*-

import logging
import os
import sys
import tempfile
import tomllib
from pathlib import Path

log = logging.getLogger(__name__)


def _resolve_settings_dir():
    """设置目录的位置：优先程序旁边的 `Settings/`，没有则用源码目录。

    Nuitka 的 `--onefile` 每次启动把内容解到临时目录，`__file__` 指向那个临时目录。
    设置写在那里，程序退出后就丢失，语言与最近打开的工程都保不住。固定到 exe 旁边的
    `Settings/`，配置即可随程序复制带走。

    English: Where the settings live: prefer the `Settings/` directory next to the
    program, fall back to the source directory.

    Nuitka's `--onefile` unpacks into a temp directory on every launch and `__file__`
    points there. Settings written into it are gone when the program exits, so both the
    language and the recent projects would be lost. Pinning them to "Settings/ next to
    the exe" makes the config portable.
    """
    beside = Path(sys.argv[0]).resolve().parent / "Settings"
    if beside.is_dir():
        return beside
    if os.path.basename(sys.argv[0]).lower().endswith(".exe"):
        try:
            beside.mkdir(parents=True, exist_ok=True)
            return beside
        except OSError:
            pass
    return Path(__file__).resolve().parent


SETTINGS_DIR = _resolve_settings_dir()
SETTINGS_PATH = SETTINGS_DIR / "settings.toml"
DEFAULT_LANGUAGE = "en"


def read_settings():
    """读整份设置。读不到时返回空字典。

    English: Read the whole settings file. Returns an empty dict when it cannot be read.
    """
    try:
        with open(SETTINGS_PATH, "rb") as stream:
            return tomllib.load(stream)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("Cannot read the settings file (%s), using defaults this time", exc)
        return {}


def write_settings(values):
    """原子写盘：先写同目录的临时文件，再替换目标文件；返回是否写成功。

    English: Atomic write: write a temp file in the same directory, then replace the
    target file; returns whether the write succeeded.
    """
    text = _dump(values)
    try:
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(
            dir=str(SETTINGS_DIR), prefix="settings-", suffix=".tmp")
    except OSError as exc:
        log.warning("Settings write failed (%s)", exc)
        return False
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temp_name, SETTINGS_PATH)
    except OSError as exc:
        log.warning("Settings write failed (%s)", exc)
        _remove_quietly(temp_name)
        return False
    return True


def read_language(default=None):
    """当前语言标签：设置文件优先，其次调用方给的默认值，最后基准语言。

    English: Current language tag: the settings file first, then the default the caller
    passed, and the base language last.
    """
    ui = read_settings().get("ui")
    if isinstance(ui, dict):
        language = ui.get("language")
        if isinstance(language, str) and language.strip():
            return language.strip()
    return default or DEFAULT_LANGUAGE


def get_value(section, key, default=None):
    """读某一项设置。缺文件、缺段、缺键或类型不对时都返回 default。

    例：`get_value("timeline", "snap", True)`。只读不写盘，因此随时可调用。

    English: Read one setting. A missing file, missing section, missing key or wrong
    type all return default.

    Example: `get_value("timeline", "snap", True)`. Read-only, never writes to disk, so
    it can be called at any time.
    """
    table = read_settings().get(section)
    if isinstance(table, dict) and key in table:
        return table[key]
    return default


def set_values(section, values):
    """把一段里的若干项写回设置文件，其余内容原样保留。

    English: Write several items of one section back to the settings file, leaving
    everything else untouched.
    """
    current = read_settings()
    table = current.get(section)
    if not isinstance(table, dict):
        table = {}
    table.update(values)
    current[section] = table
    return write_settings(current)


def write_language(language):
    """把语言写进设置文件，其余设置原样保留。

    English: Write the language into the settings file, leaving the other settings
    untouched.
    """
    values = read_settings()
    ui = values.get("ui")
    if not isinstance(ui, dict):
        ui = {}
    ui["language"] = str(language)
    values["ui"] = ui
    return write_settings(values)


def _remove_quietly(path):
    """删临时文件。删不掉也不影响主流程。

    English: Delete the temp file. Failing to delete it does not affect the main flow.
    """
    try:
        os.remove(path)
    except OSError as exc:
        log.warning("Cannot delete the temp file (%s): %s", path, exc)


def _dump(values):
    """把字典写成 TOML 文本：先写顶层标量，再逐段写 `[section]`。

    English: Render the dict as TOML text: top-level scalars first, then each
    `[section]` one by one.
    """
    lines = []
    for key, value in values.items():
        if not isinstance(value, dict):
            lines.append("%s = %s" % (key, _format_value(value)))
    for section, table in values.items():
        if not isinstance(table, dict):
            continue
        if lines:
            lines.append("")
        lines.append("[%s]" % section)
        for key, value in table.items():
            lines.append("%s = %s" % (key, _format_value(value)))
    return "\n".join(lines).strip() + "\n"


def _format_value(value):
    """把标量转成 TOML 字面量。字符串统一用双引号并转义，列表写成 TOML 数组。

    English: Turn a scalar into a TOML literal. Strings always use double quotes and
    escapes; lists become TOML arrays.
    """
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_format_value(item) for item in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % text


RECENT_LIMIT = 10


def read_recent_projects():
    """最近打开的工程路径。列表最多 10 条，最近的排在最前。

    English: Recently opened project paths. A list of at most 10 entries, the most
    recent first.
    """
    projects = read_settings().get("recent")
    if not isinstance(projects, dict):
        return []
    items = projects.get("projects")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, str) and item][:RECENT_LIMIT]


def remember_recent_project(path, limit=RECENT_LIMIT):
    """把 `path` 放到最近列表最前（去重、封顶 `limit` 条），写盘，返回新列表。

    列表中最先被点击的工程，下次排在最前面。

    English: Put `path` at the front of the recent list (deduplicated, capped at
    `limit` entries), write it to disk, and return the new list.

    The project clicked first inside the list goes to the very front next time.
    """
    path = str(path)
    items = [item for item in read_recent_projects()
             if os.path.normcase(item) != os.path.normcase(path)]
    items.insert(0, path)
    items = items[:limit]
    set_values("recent", {"projects": items})
    return items
