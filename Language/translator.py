# -*- coding: utf-8 -*-

from PySide6.QtCore import QLocale, QTranslator

from . import registry
from .lang_file import BASE_LANGUAGE
from .qt_bridge import key_for_source, section_for_context


class LangTranslator(QTranslator):
    """从 `.lang` 查译文的 Qt 翻译器。

    失败路径：上下文不认识、源文推不出 key、译文缺键，三者一律返回空串。此时由 Qt
    回退到英文源文，不会显示裸键名。

    English: A Qt translator that looks translations up in `.lang`.

    Failure paths: unknown context, a source text that yields no key, a missing
    translation. All three return an empty string, so Qt falls back to the English
    source text and a bare key name is never shown.
    """

    def __init__(self, parent=None):
        super().__init__(parent)

    def translate(self, context, source_text, disambiguation=None, n=-1):
        """查不到译文时原样返回源文，不要把空串交给 Qt。

        `PySide6` 会把 Python 返回的空串当作最终结果直接显示，界面会出现空白而不是英文
        源文。因此这里显式退回 `source_text`，界面上也就不会出现裸键名。

        English: When no translation is found, return the source text unchanged. Never
        hand Qt an empty string.

        `PySide6` treats an empty string returned from Python as the final result and
        shows it directly, so the UI would go blank instead of showing the English
        source text. That is why this explicitly falls back to `source_text`, which also
        keeps a bare key name off the UI.
        """
        section = section_for_context(context)
        if section is None:
            return source_text
        key = key_for_source(source_text)
        if key is None:
            return source_text
        return registry.lookup(section, key, source=source_text) or source_text

    def isEmpty(self):
        """没有任何可用译文时返回真，Qt 可以跳过本翻译器。这只是捷径，不影响正确性。

        English: True when there is no usable translation at all, so Qt may skip this
        translator. This is only a shortcut and does not affect correctness.
        """
        return not registry.available_languages()


def install_language(app, language=None):
    """装载语言并安装翻译器，返回实际生效的语言标签。

    翻译器以 `app` 为父对象交给 Qt 托管，避免被 Python 回收。

    English: Load a language and install the translator, returning the language tag
    that actually took effect.

    The translator is handed to Qt with `app` as its parent so Python cannot garbage
    collect it.
    """
    applied = registry.set_language(language)
    translator = LangTranslator(app)
    app.installTranslator(translator)
    app._lang_translator = translator
    return applied


def system_language():
    """系统界面语言标签。`Language/` 下没有对应文件时退回基准语言。

    例：中文 Windows 上 QLocale 给出 `zh_CN`，正好对上 `Language/zh_CN.lang`。

    English: The system UI language tag. Falls back to the base language when there is no
    matching file under `Language/`.

    Example: on Chinese Windows QLocale gives `zh_CN`, which lines up exactly with
    `Language/zh_CN.lang`.
    """
    return registry.match_locale(QLocale.system().name()) or BASE_LANGUAGE
