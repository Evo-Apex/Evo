"""共享 CSV 读表辅助：统一处理多编码探测、制表符分隔检测、表头与多余列校验及空行过滤。"""

import csv
import io

from release import Stop


def read_csv_table(path, columns, *, extra=(), init_cmd=None, extra_col_hint=None):
    """读一张 CSV 或 TSV 表，返回 [(行号, {列名: 内容}), ...]（空行跳过）。"""
    try:
        raw = path.read_bytes()
    except OSError:
        hint = f"（先运行 {init_cmd} 建示例表）" if init_cmd else ""
        raise Stop(f"找不到 {path}{hint}") from None
    encodings = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "gb18030")
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise Stop(f"{path.name} 读不出来：用 Excel 另存为「CSV UTF-8（逗号分隔）」再试")
    first = text.split("\n", 1)[0]
    delimiter = "\t" if "\t" in first and "," not in first else ","
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    header = [cell.strip() for cell in rows[0]] if rows else []
    while header and not header[-1]:
        header.pop()
    cols = list(columns)
    extras = list(extra)
    if header[:len(cols)] != cols or header[len(cols):] != extras[:len(header) - len(cols)]:
        raise Stop(f"{path.name} 第 1 行（表头）要是：{','.join(cols)}"
                   + (f"（后面可以再加：{','.join(extras)}）" if extras else "") + f"\n    现在是：{','.join(header)}")
    names = [*cols, *extras]
    out = []
    for number, row in enumerate(rows[1:], start=2):
        cells = [" ".join(cell.split()) for cell in row] + [""] * len(names)
        if extra_col_hint is not None and any(c.strip() for c in row[len(names):]):
            raise Stop(f"{path.name} 第 {number} 行多了一列（{extra_col_hint}）")
        if any(cells[:len(names)]):
            out.append((number, dict(zip(names, cells))))
    return out
