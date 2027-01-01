# -*- coding: utf-8 -*-

import re

# Qt 上下文与 .lang section 的对应关系。新增带界面的类时在这里加一行。
# Qt context to .lang section. A new class with a UI only needs one more line here.
QT_CONTEXT_SECTIONS = {
    "BakerMovie": "ui",
    "AboutDialog": "dialog",
}

# 无法由规则推导的源文在这里逐个登记，一项就是一条源文与 key 的对应。
# 这里只登记 key，不登记译文，译文只存在于 `.lang` 中。
# Source texts that cannot be derived mechanically are registered here one by one: source text -> key.
# Only keys are registered here, never translations; translations live only in `.lang`.
EXCEPTION_KEYS = {
    "About BakerMovie": "about_title",
    "00:00:00 / 00:00:00": "time_zero",
    "CREATED BY TSUNAMI 2025 - 2026": "credits",
}

# 产品名与口号不翻译、不改写。
# Product names and taglines are never translated and never rewritten.
NEVER_TRANSLATE = ("BakerMovie", "创作无制限")

# key 最多 3 个词。超过说明该拆键，这里直接放弃翻译。
# A key holds at most 3 words. Going over means the key should be split, so translation is skipped here.
MAX_KEY_WORDS = 3

_PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")


def section_for_context(context):
    """把 Qt 上下文映射成 `.lang` 的 section。未知上下文返回 None，不做翻译。

    English: Map a Qt context to a `.lang` section. An unknown context returns None, no
    translation.
    """
    return QT_CONTEXT_SECTIONS.get(context)


def key_for_source(source_text):
    """把英文源文映射成 `.lang` 的 key。

    返回 None 表示这条不该查翻译：品牌名、纯符号、数字，或词数超过上限。
    此时 Qt 直接显示源文，因此界面不会出现裸键名。

    English: Map an English source text to its `.lang` key.

    Returning None means this string should not be looked up: a brand name, pure symbols,
    numbers, or more words than the limit. Qt then shows the source text directly, so a
    bare key name never reaches the UI.
    """
    if not source_text or source_text in NEVER_TRANSLATE:
        return None
    if source_text in EXCEPTION_KEYS:
        return EXCEPTION_KEYS[source_text]
    plain = _PLACEHOLDER_RE.sub(" ", source_text)
    words = _WORD_RE.findall(plain)
    if not words or len(words) > MAX_KEY_WORDS:
        return None
    key = "_".join(word.lower() for word in words)
    if not any(ch.isalpha() for ch in key):
        return None
    return key
