# -*- coding: utf-8 -*-

from .lang_file import BASE_LANGUAGE, LANGUAGE_DIR, LangFile, read_lang
from .registry import (available_languages, current_language, load_language,
                       match_locale, set_language, text)


def install_language(app, language=None):
    """装载语言并安装 Qt 翻译器，返回实际生效的语言标签。

    Qt 侧的 translator 延迟导入。这样 `Language` 的数据层（lang_file/registry）在没有
    Qt 的环境里也能被脚本和测试使用。

    English: Load a language and install the Qt translator, then return the language
    tag that actually took effect.

    The Qt-side translator is imported lazily, so the `Language` data layer
    (lang_file/registry) can still be used by scripts and tests in an environment
    without Qt.
    """
    from .translator import install_language as _install
    return _install(app, language)


def system_language():
    """系统界面语言标签。没有对应 `.lang` 时返回基准语言。

    English: The system UI language tag. Returns the base language when there is no
    matching `.lang`.
    """
    from .translator import system_language as _system
    return _system()


__all__ = ["BASE_LANGUAGE", "LANGUAGE_DIR", "LangFile", "available_languages",
           "current_language", "install_language", "load_language", "match_locale",
           "read_lang", "set_language", "system_language", "text"]
