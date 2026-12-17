"""只在导出时重排 Evo 文本日志。开发工具按原写入顺序分析本地日志和导出的副本。"""

import re

# 仅认行首时间戳 保留消息内截图时间不另起记录
_STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{3})?"
_COLUMN = "  │  "
# 此处有意为之 faulthandler 无时间戳单独成块 避免崩溃栈挂到前一条日志下
_START = re.compile(rf"^({_STAMP}) |^(?=Fatal Python error:|Windows fatal exception:)", re.MULTILINE)
_ENTRY = re.compile(rf"^({_STAMP})({_COLUMN}| )(.*)")
# 兼容老无级别日志与新 [INFO]/[WARN]/[ERROR] 日志 供分析工具单点剥离级别前缀
_LEVEL = re.compile(r"^\[(?:DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)\] ")


def _records(source):
    """按写入顺序切块。保留文件开头的残段和块内的所有续行，只去掉块间的一个换行。"""
    stamp, pos = None, 0
    for match in _START.finditer(source):
        if match.start():
            yield stamp, source[pos:match.start()].removesuffix("\n").removesuffix("\r")
        stamp, pos = match.group(1), match.end()
    yield stamp, source[pos:].removesuffix("\n").removesuffix("\r")


def newest_first(text):
    """同秒多条、时钟回拨都按写入顺序倒排。保留 BOM 和末行是否已写完。"""
    parts = []
    day = None
    for stamp, body in _records(text.removeprefix("\ufeff")):
        if stamp:
            if day and day != stamp[:10]:
                parts.append("")  # 跨日插空行分隔
            day = stamp[:10]
            body = stamp + _COLUMN + body
        parts.append(body)
    if day is None:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    parts.reverse()
    if text.endswith("\n"):
        parts.append("")
    return bom + newline.join(parts)


def chronological_entries(path):
    """开发工具只用带时间的首行。按首条记录的分栏符判定整份日志格式，兼容旧压缩包，假设单文件不混拼新旧格式。"""
    with open(path, encoding="utf-8-sig", errors="replace") as stream:
        newest = None
        rows = []
        for line in stream:
            match = _ENTRY.match(line)
            if not match:
                continue
            stamp, separator, message = match.groups()
            message = _LEVEL.sub("", message, count=1)
            if newest is None:
                # 此处有意为之 仅按首条记录分栏符判定整份日志格式 假设单文件内不混拼新旧排版
                newest = separator == _COLUMN
            if newest:
                rows.append((stamp, message))
            else:
                yield stamp, message
    yield from reversed(rows)
