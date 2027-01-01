# -*- coding: utf-8 -*-

import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from Language.lang_file import (BASE_LANGUAGE, LANGUAGE_DIR, placeholders,
                                read_lang)

META_SKIP = ("meta",)


def compare(base, other):
    """返回差异清单：缺少的键、多出的键、占位符不一致。

    English: Return the difference report: missing keys, extra keys, placeholder
    mismatches.
    """
    report = {"missing": [], "extra": [], "placeholders": []}
    sections = set(base.sections) | set(other.sections)
    for section in sorted(sections - set(META_SKIP)):
        base_keys = set(base.keys(section))
        other_keys = set(other.keys(section))
        for key in sorted(base_keys - other_keys):
            report["missing"].append("%s.%s" % (section, key))
        for key in sorted(other_keys - base_keys):
            report["extra"].append("%s.%s" % (section, key))
        for key in sorted(base_keys & other_keys):
            base_value = base.value(section, key)
            other_value = other.value(section, key)
            if placeholders(base_value) != placeholders(other_value):
                report["placeholders"].append(
                    "%s.%s：源文 %s / 译文 %s" % (section, key,
                                              list(placeholders(base_value)),
                                              list(placeholders(other_value))))
    return report


def print_report(language, report):
    """把差异打印成便于阅读的文本。

    English: Print the differences in a human-readable form.
    """
    problems = sum(len(items) for items in report.values())
    if problems == 0:
        print("[ok] %s：与 %s 一致" % (language, BASE_LANGUAGE))
        return 0
    print("[diff] %s：共 %d 处差异" % (language, problems))
    for title, label in (("missing", "缺少的键（会回退成英文）"),
                         ("extra", "多出的键（源文里没有）"),
                         ("placeholders", "占位符不一致（会回退成英文）")):
        items = report[title]
        if not items:
            continue
        print("  %s：" % label)
        for item in items:
            print("    - " + item)
    return problems


def main(argv):
    base = read_lang(LANGUAGE_DIR / (BASE_LANGUAGE + ".lang"))
    for warning in base.warnings:
        print("[warn] %s.lang：%s" % (BASE_LANGUAGE, warning))
    others = argv or sorted(path.stem for path in LANGUAGE_DIR.glob("*.lang"))
    total = 0
    for language in others:
        if language == BASE_LANGUAGE:
            continue
        lang = read_lang(LANGUAGE_DIR / (language + ".lang"))
        for warning in lang.warnings:
            print("[warn] %s.lang：%s" % (language, warning))
        total += print_report(language, compare(base, lang))
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
