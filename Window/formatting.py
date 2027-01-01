# -*- coding: utf-8 -*-

def format_timecode(ms):
    """毫秒 → hh:mm:ss；负值按 0 处理。整体显示模板 `time_text` 在 `.lang` 里。

    English: Milliseconds -> hh:mm:ss; negative values are treated as 0. The overall display
    template `time_text` lives in `.lang`.
    """
    total = max(0, int(ms)) // 1000
    return "%02d:%02d:%02d" % (total // 3600, (total % 3600) // 60,
                               total % 60)
