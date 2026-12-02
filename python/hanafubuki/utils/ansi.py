"""ANSI 转义序列与彩色输出支持"""

from __future__ import annotations

import os
import re
import sys
import unicodedata

ANSI_RE = re.compile(r"\033\[[0-?]*[ -/]*[@-~]")
"""匹配 SGR 等 CSI 转义序列"""


class AnsiPalette:
    """ANSI 颜色调色板

    `enabled=False` 时所有方法返回原文本, 便于在重定向到文件时输出纯文本。
    """

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    _RED = "\033[31m"
    _GREEN = "\033[32m"
    _YELLOW = "\033[33m"
    _BLUE = "\033[34m"
    _MAGENTA = "\033[35m"
    _CYAN = "\033[36m"
    _BRIGHT_RED = "\033[91m"
    _BRIGHT_GREEN = "\033[92m"
    _BRIGHT_YELLOW = "\033[93m"
    _BRIGHT_BLUE = "\033[94m"
    _BRIGHT_CYAN = "\033[96m"

    def __init__(self, enabled: bool | None = None) -> None:
        self.enabled = supports_color() if enabled is None else enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"{code}{text}{self.RESET}"

    def red(self, text: str) -> str:
        return self._wrap(self._RED, text)

    def green(self, text: str) -> str:
        return self._wrap(self._GREEN, text)

    def yellow(self, text: str) -> str:
        return self._wrap(self._YELLOW, text)

    def blue(self, text: str) -> str:
        return self._wrap(self._BLUE, text)

    def magenta(self, text: str) -> str:
        return self._wrap(self._MAGENTA, text)

    def cyan(self, text: str) -> str:
        return self._wrap(self._CYAN, text)

    def bright_red(self, text: str) -> str:
        return self._wrap(self._BRIGHT_RED, text)

    def bright_green(self, text: str) -> str:
        return self._wrap(self._BRIGHT_GREEN, text)

    def bright_yellow(self, text: str) -> str:
        return self._wrap(self._BRIGHT_YELLOW, text)

    def bright_blue(self, text: str) -> str:
        return self._wrap(self._BRIGHT_BLUE, text)

    def bright_cyan(self, text: str) -> str:
        return self._wrap(self._BRIGHT_CYAN, text)

    def bold(self, text: str) -> str:
        return self._wrap(self.BOLD, text)

    def dim(self, text: str) -> str:
        return self._wrap(self.DIM, text)


def supports_color(stream: object | None = None) -> bool:
    """判断输出流是否支持 ANSI 颜色

    规则: 设置了 NO_COLOR 则禁用; FORCE_COLOR 强制启用; TERM=dumb 禁用;
    否则要求流是 TTY。
    """
    target = stream if stream is not None else sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    return bool(getattr(target, "isatty", lambda: False)())


def strip_ansi(text: str) -> str:
    """移除文本中的 ANSI 转义序列"""
    return ANSI_RE.sub("", text)


def _char_width(char: str) -> int:
    """估算单个字符的终端显示宽度: 组合字符 0, 全角/宽字符 2, 其他 1"""
    if unicodedata.combining(char):
        return 0
    if unicodedata.east_asian_width(char) in ("F", "W"):
        return 2
    return 1


def visible_width(text: str) -> int:
    """计算忽略 ANSI 转义后的显示宽度"""
    return sum(_char_width(char) for char in strip_ansi(text))


def pad_visible(text: str, width: int, align: str = "left") -> str:
    """按显示宽度补齐空格

    Args:
        text: 可能含 ANSI 序列的文本
        width: 目标显示宽度
        align: left / right / center
    """
    gap = width - visible_width(text)
    if gap <= 0:
        return text
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def truncate_visible(text: str, max_width: int, suffix: str = "…") -> str:
    """按显示宽度截断文本, 保持 ANSI 序列完整"""
    if max_width <= 0:
        return ""
    if visible_width(text) <= max_width:
        return text
    suffix_width = visible_width(suffix)
    available = max_width - suffix_width
    if available <= 0:
        return suffix[:max_width]

    result: list[str] = []
    width = 0
    index = 0
    while index < len(text) and width < available:
        match = ANSI_RE.match(text, index)
        if match is not None:
            result.append(match.group(0))
            index = match.end()
            continue
        char = text[index]
        char_width = _char_width(char)
        if width + char_width > available:
            break
        result.append(char)
        width += char_width
        index += 1
    truncated = "".join(result) + suffix
    if ANSI_RE.search(text) and AnsiPalette.RESET not in truncated:
        truncated += AnsiPalette.RESET
    return truncated
