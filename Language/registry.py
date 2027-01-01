# -*- coding: utf-8 -*-

import logging

from .lang_file import (BASE_LANGUAGE, LANGUAGE_DIR, LangFile, placeholders,
                        read_lang)

log = logging.getLogger(__name__)

_chain = ()        # 当前生效的回退链，元素是 LangFile，按优先级从高到低 / The fallback chain in effect; elements are LangFile, highest priority first
_loaded = {}       # 语言标签到 LangFile 的映射，缓存用；文件读入内存后不再反复读盘 / Language tag to LangFile; a cache, so a file is not re-read once in memory
_current = BASE_LANGUAGE


def language_path(language):
    """把语言标签解析成 `Language/<标签>.lang` 路径。非法标签返回 None。

    English: Resolve a language tag to `Language/<tag>.lang`. An invalid tag returns None.
    """
    if not language:
        return None
    if any(ch in language for ch in "/\\:") or language in (".", ".."):
        return None
    if not all(ch.isalnum() or ch in "_-" for ch in language):
        return None
    return LANGUAGE_DIR / (language + ".lang")


def available_languages():
    """`Language/` 下已有的语言标签。放入一份新文件即可使用该语言。

    English: The language tags already present under `Language/`. Adding a new file is
    enough to make that language available.
    """
    return sorted(path.stem for path in LANGUAGE_DIR.glob("*.lang"))


# 地区变体：locale 没有一模一样的那份文件时，按这几条落到相近的一份
# Region variants: when the locale has no exact file, these map it to the closest one.
_LOCALE_ALIASES = {
    "zh_HK": "zh_TW",      # 香港 / Hong Kong
    "zh_MO": "zh_TW",      # 澳门 / Macau
    "zh_SG": "zh_CN",      # 新加坡 / Singapore
}


def match_locale(name):
    """把系统 locale（如 `ja_JP`）匹配到已装的语言标签。认不出来时返回 None。

    匹配顺序依次为：完全一致，地区别名（香港、澳门落到繁体），同语种（`ja_JP` 取 `ja`），
    以上都不成立即无匹配。

    English: Match the system locale (e.g. `ja_JP`) to an installed language tag. Returns
    None when nothing matches.

    Order: exact match, then region alias (Hong Kong and Macau fall to Traditional
    Chinese), then same language (`ja_JP` -> `ja`), otherwise no match.
    """
    if not name:
        return None
    available = available_languages()
    if name in available:
        return name
    alias = _LOCALE_ALIASES.get(name)
    if alias in available:
        return alias
    short = name.split("_")[0]
    if short in available:
        return short
    for tag in available:
        if tag.split("_")[0] == short:
            return tag
    return None


def load_language(language):
    """读一份 `.lang` 并缓存。文件不存在时返回 None。

    English: Read one `.lang` file and cache it. A missing file returns None.
    """
    if language in _loaded:
        return _loaded[language]
    path = language_path(language)
    if path is None or not path.is_file():
        log.warning("Translation file not found: %s", language)
        return None
    lang = read_lang(path)
    for warning in lang.warnings:
        log.warning("Translation file %s: %s", path.name, warning)
    _loaded[language] = lang
    return lang


def clear_cache():
    """丢掉已读入的文件，改完 `.lang` 后重新加载时用。多次调用结果相同。

    English: Drop the files already read in. Used to reload after editing `.lang`;
    calling it repeatedly has the same result.
    """
    _loaded.clear()


def set_language(language):
    """切换当前语言并建好回退链，返回实际生效的语言标签。

    文件缺失时退回基准语言，不抛异常。

    English: Switch the current language and build the fallback chain, then return the
    language tag that actually took effect.

    A missing file falls back to the base language instead of raising.
    """
    global _chain, _current
    requested = language or BASE_LANGUAGE
    chain = []
    lang = load_language(requested)
    if lang is None:
        log.warning("Language %s unavailable, falling back to base language %s", requested, BASE_LANGUAGE)
    else:
        chain.append(lang)
        fallback = lang.fallback
        if fallback and fallback != lang.language:
            fallback_lang = load_language(fallback)
            if fallback_lang is not None:
                chain.append(fallback_lang)
    base = load_language(BASE_LANGUAGE)
    if base is None:
        log.warning("Missing base language file %s.lang", BASE_LANGUAGE)
    elif base not in chain:
        chain.append(base)
    _chain = tuple(chain)
    _current = chain[0].language if chain else BASE_LANGUAGE
    return _current


def current_language():
    """当前生效的语言标签。

    English: The language tag currently in effect.
    """
    return _current


def lookup(section, key, source=None):
    """按回退链取译文。缺键返回 None。

    占位符与源文不一致的译文会被跳过并告警。宁可回退，也不在运行时抛异常。

    English: Look up a translation along the fallback chain. A missing key returns None.

    A translation whose placeholders do not match the source text is skipped with a
    warning. Falling back is preferred over raising at runtime.
    """
    base = _loaded.get(BASE_LANGUAGE)
    expected = source
    if expected is None and base is not None:
        expected = base.value(section, key)
    for lang in _chain:
        value = lang.value(section, key)
        if value is None:
            continue
        if expected is not None and placeholders(value) != placeholders(expected):
            log.warning("Placeholders do not match the source text, skipped: %s.%s (%s)",
                        section, key, lang.language)
            continue
        return value
    return None


def text(section, key, **kwargs):
    """给手写代码用的取词函数。

    缺键时不显示裸键名：先退到英文源文（`en.lang` 里的值），连源文都没有才用 key
    本身拼一个可读的占位，并记一条告警。

    English: The string lookup used by hand-written code.

    On a missing key a bare key name is never shown: it falls back to the English source
    text (the value in `en.lang`), and only when even that is missing does it build a
    readable placeholder from the key itself, and log a warning.
    """
    value = lookup(section, key)
    if value is None:
        log.warning("Missing string: %s.%s", section, key)
        value = key.replace("_", " ").capitalize()
    if kwargs:
        try:
            return value.format(**kwargs)
        except (KeyError, IndexError, ValueError) as exc:
            log.warning("String %s.%s does not match the arguments (%s), returned as is",
                        section, key, exc)
    return value


def load_all():
    """一次性读入所有语言文件，对比脚本与测试使用。

    English: Read in every language file at once, for the compare script and tests.
    """
    return {lang: load_language(lang) for lang in available_languages()}


def _chain_languages():
    """当前回退链上的语言标签，测试使用。

    English: The language tags on the current fallback chain, for tests.
    """
    return tuple(lang.language for lang in _chain)


def _lang_file(language):
    """取一份指定的 LangFile。没读过就现读，测试与脚本使用。

    English: Get the LangFile for the given tag. A file not read yet is read on the spot,
    for tests and scripts.
    """
    lang = load_language(language)
    return lang if isinstance(lang, LangFile) else None
