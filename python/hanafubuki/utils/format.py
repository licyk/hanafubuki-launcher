"""格式化显示：大小、速度、时长、表格、键值、JSON"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Sequence

from hanafubuki.utils.ansi import pad_visible, strip_ansi, truncate_visible, visible_width

_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def format_size(num_bytes: float, decimals: int = 1, binary: bool = True) -> str:
    """把字节数格式化为人类可读大小

    Args:
        num_bytes: 字节数
        decimals: 小数位数
        binary: True 使用 1024 进制 (KB/MB), False 使用 1000 进制
    """
    value = float(num_bytes)
    if value < 0:
        return "-" + format_size(-value, decimals, binary)
    base = 1024 if binary else 1000
    for unit in _SIZE_UNITS:
        if abs(value) < base or unit == _SIZE_UNITS[-1]:
            if unit == "B":
                # 字节级别取整显示
                return f"{int(value)} {unit}"
            text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
            return f"{text} {unit}"
        value /= base
    return f"{value} B"


def format_speed(bytes_per_second: float, binary: bool = True) -> str:
    """格式化下载速度"""
    if bytes_per_second <= 0:
        return "--/s"
    return f"{format_size(bytes_per_second, binary=binary)}/s"


def format_duration(seconds: float) -> str:
    """把秒数格式化为 `H:MM:SS` 或 `MM:SS`"""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_timestamp(epoch: float | None) -> str:
    """把 Unix 时间戳格式化为本地时间 `YYYY-MM-DD HH:MM:SS`; None 返回 `-`"""
    if not epoch:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


def render_table(
    headers: Sequence[str],
    rows: Iterable[Sequence[object]],
    *,
    aligns: Sequence[str] | None = None,
    max_width: int | None = None,
) -> str:
    """渲染对齐的文本表格 (支持含 ANSI 颜色的单元格)

    Args:
        headers: 表头
        rows: 每行的单元格
        aligns: 每列对齐方式 (left/right/center), 默认全部左对齐
        max_width: 最大总宽度, 超出时压缩最宽的列
    """
    materialized = [[str(cell) if cell is not None else "" for cell in row] for row in rows]
    column_count = len(headers)
    column_widths = [visible_width(str(header)) for header in headers]
    for row in materialized:
        for index in range(min(column_count, len(row))):
            column_widths[index] = max(column_widths[index], visible_width(row[index]))

    if max_width is not None:
        separator_overhead = 2 * (column_count - 1)
        while sum(column_widths) + separator_overhead > max_width and max(column_widths) > 8:
            widest = column_widths.index(max(column_widths))
            column_widths[widest] -= 1

    align_list = list(aligns) if aligns else ["left"] * column_count

    def render_row(cells: Sequence[str]) -> str:
        parts: list[str] = []
        for index in range(column_count):
            cell = cells[index] if index < len(cells) else ""
            width = column_widths[index]
            if visible_width(cell) > width:
                cell = truncate_visible(cell, width)
            parts.append(pad_visible(cell, width, align_list[index] if index < len(align_list) else "left"))
        return "  ".join(parts)

    lines = [render_row(list(headers))]
    lines.append("  ".join("-" * width for width in column_widths))
    lines.extend(render_row(row) for row in materialized)
    return "\n".join(lines)


def render_key_values(pairs: Iterable[tuple[str, object]], *, key_width: int = 14, indent: str = "  ") -> str:
    """渲染键值对列表"""
    pairs = list(pairs)
    width = max((visible_width(key) for key, _ in pairs), default=0)
    width = max(width, key_width)
    lines = []
    for key, value in pairs:
        text = "" if value is None else str(value)
        lines.append(f"{indent}{pad_visible(key, width)} : {text}")
    return "\n".join(lines)


def to_json(data: object, *, indent: int = 2, sort_keys: bool = False) -> str:
    """序列化为便于阅读的 JSON (保留非 ASCII 字符)"""
    return json.dumps(data, ensure_ascii=False, indent=indent, sort_keys=sort_keys, default=str)


def plain_length(text: str) -> int:
    """返回去除 ANSI 后的字符数"""
    return len(strip_ansi(text))
