# -*- coding: utf-8 -*-

import re
import sys
from pathlib import Path


def _resolve_language_dir():
    """语言文件目录的位置：优先程序旁边的 `Language/`（目录里有 .lang 就用它），
    否则用打包进程序的那一份。

    这样单文件版（`--onefile` 把内容解到临时目录）也能在放入一个 xx.lang 后直接使用
    新语言，不必重新打包。源码运行时两个位置是同一个目录。

    English: Where the language files live: prefer the `Language/` directory next to the
    program (used when it holds any .lang), otherwise use the copy bundled into the
    package.

    That way the single-file build (`--onefile` unpacks into a temp directory) still picks
    up a new language from an added xx.lang without repacking. When running from source
    both locations are the same directory.
    """
    beside = Path(sys.argv[0]).resolve().parent / "Language"
    if beside.is_dir() and any(beside.glob("*.lang")):
        return beside
    return Path(__file__).resolve().parent


# 基准语言。它必须存在，也是回退链的最后一站。
# The base language. It must exist, and it is the last stop of the fallback chain.
BASE_LANGUAGE = "en"
# 语言文件所在目录，不写死路径。
# Directory holding the language files. The path is never hard-coded.
LANGUAGE_DIR = _resolve_language_dir()

META_SECTION = "meta"
# [meta] 中必须写全的四项。
# The four items that must all be present in [meta].
REQUIRED_META = ("language", "name", "version", "fallback")
# 注释行首字符。`#` 只在行首才算注释，行内的 `#` 属于值的一部分。
# Comment prefixes. A `#` only counts as a comment when it starts the line; an inline `#` is part of the value.
_COMMENT_PREFIXES = (";", "#")

_PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")


class LangFile(object):
    """一份 `.lang` 文件解析后的结果。

    字段：
        path     文件路径
        meta     `[meta]` 段的键值（language / name / version / fallback）
        sections 其余各段的键值：section → {key: value}
        warnings 解析过程中的告警。坏行被跳过，不抛异常。

    English: The parse result of one `.lang` file.

    Fields:
        path     file path
        meta     key/values of the `[meta]` section (language / name / version / fallback)
        sections key/values of the other sections: section -> {key: value}
        warnings warnings raised while parsing. Bad lines are skipped, nothing is raised.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.meta = {}
        self.sections = {}
        self.warnings = []

    @property
    def language(self):
        """语言标签。没有 `[meta] language` 时退回文件名。

        English: The language tag. Falls back to the file name when there is no
        `[meta] language`.
        """
        return self.meta.get("language") or self.path.stem

    @property
    def name(self):
        return self.meta.get("name") or self.language

    @property
    def fallback(self):
        return self.meta.get("fallback") or BASE_LANGUAGE

    def value(self, section, key):
        """取译文。没有译文时返回 None，调用方按回退链继续查找。

        English: Look up a translation. Returns None when there is none; the caller
        keeps walking the fallback chain.
        """
        return self.sections.get(section, {}).get(key)

    def keys(self, section):
        return tuple(sorted(self.sections.get(section, {})))


def read_lang(path):
    """读取并解析一份 `.lang`。永不抛异常，坏行记入 warnings。

    English: Read and parse one `.lang` file. It never raises; bad lines go into warnings.
    """
    lang = LangFile(path)
    try:
        raw = lang.path.read_text(encoding="utf-8")
    except FileNotFoundError:
        lang.warnings.append("文件不存在：%s" % lang.path.name)
        return lang
    except OSError as exc:
        lang.warnings.append("读取失败（%s）：%s" % (lang.path.name, exc))
        return lang
    except UnicodeDecodeError as exc:
        # 不是 UTF-8：按替换字符读入，坏一行不会让整个程序崩掉。
        # Not UTF-8: read with replacement characters, so one bad line never crashes the whole app.
        lang.warnings.append("不是 UTF-8 编码（%s），已按替换字符读入" % exc)
        raw = lang.path.read_bytes().decode("utf-8", errors="replace")

    section = None
    for number, line in enumerate(raw.splitlines(), 1):
        text = line.strip()
        if not text or text.startswith(_COMMENT_PREFIXES):
            continue
        if text.startswith("[") and text.endswith("]"):
            section = text[1:-1].strip()
            lang.sections.setdefault(section, {})
            continue
        if "=" not in text:
            lang.warnings.append("第 %d 行缺少 =，已跳过" % number)
            continue
        if section is None:
            lang.warnings.append("第 %d 行出现在 [section] 之前，已跳过" % number)
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        if not key:
            lang.warnings.append("第 %d 行键名为空，已跳过" % number)
            continue
        if section == META_SECTION:
            lang.meta[key] = value.strip()
        else:
            lang.sections[section][key] = unescape(value.strip())
    _check_meta(lang)
    return lang


def _check_meta(lang):
    """检查 `[meta]` 是否写全。缺项只告警，不阻止使用这份文件。

    English: Check that `[meta]` is complete. A missing item only warns and never stops
    this file from being used.
    """
    for item in REQUIRED_META:
        if not lang.meta.get(item):
            lang.warnings.append("[meta] 缺少 %s" % item)


def unescape(value):
    """还原值里的 `\\n`。值必须保持单行，换行用转义表示。

    English: Restore the `\\n` inside a value. Values must stay on one line, so newlines
    are escaped.
    """
    return value.replace("\\n", "\n")


def placeholders(value):
    """取出占位符集合（`{0}` 与 `{name}` 都识别），用于校验源文与译文的占位符。

    English: Extract the set of placeholders (`{0}` and `{name}` both count), used to
    validate the placeholders of the source text against the translation.
    """
    if value is None:
        return ()
    return tuple(sorted(set(_PLACEHOLDER_RE.findall(value))))
