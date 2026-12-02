"""终端输出与交互：带颜色的消息、分隔线、确认提示"""

from __future__ import annotations

import os
import shutil
import sys
from typing import TextIO

from hanafubuki.utils.ansi import AnsiPalette, supports_color, truncate_visible, visible_width

_WINDOWS_VT_ENABLED = False


def enable_windows_vt() -> bool:
    """在 Windows 上为控制台启用虚拟终端处理 (ANSI 转义支持)

    仅 Windows 需要且有效; 其他平台直接返回 True。
    """
    global _WINDOWS_VT_ENABLED
    if _WINDOWS_VT_ENABLED or not sys.platform.startswith("win"):
        return True
    if not sys.stdout.isatty():
        return False
    try:
        import ctypes
        import ctypes.wintypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.wintypes.DWORD()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            new_mode = mode.value | 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            if kernel32.SetConsoleMode(handle, new_mode):
                _WINDOWS_VT_ENABLED = True
                return True
    except Exception:
        return False
    return False


_VT_READY = enable_windows_vt()
_PALETTE = AnsiPalette(enabled=supports_color() and _VT_READY)


def palette() -> AnsiPalette:
    """返回全局调色板"""
    return _PALETTE


def set_color_enabled(enabled: bool | None) -> None:
    """全局启用或禁用颜色 (None 表示自动检测)"""
    global _PALETTE
    if enabled is None:
        _PALETTE = AnsiPalette(enabled=supports_color() and enable_windows_vt())
    else:
        _PALETTE = AnsiPalette(enabled=enabled)


def color_enabled() -> bool:
    """当前是否启用颜色输出"""
    return _PALETTE.enabled


def terminal_width(stream: TextIO | None = None, default: int = 80) -> int:
    """获取终端列宽, 非 TTY 时返回默认值"""
    target = stream if stream is not None else sys.stdout
    try:
        if getattr(target, "isatty", lambda: False)():
            return max(20, shutil.get_terminal_size(fallback=(default, 20)).columns)
    except Exception:
        pass
    return default


def eprint(*values: object, sep: str = " ", end: str = "\n") -> None:
    """输出到 stderr"""
    print(*values, sep=sep, end=end, file=sys.stderr, flush=True)


def print_info(message: str, *, prefix: str = "INFO") -> None:
    """输出信息消息"""
    print(f"{_PALETTE.bold(_PALETTE.bright_blue(prefix))} {message}", flush=True)


def print_success(message: str, *, prefix: str = " OK ") -> None:
    """输出成功消息"""
    print(f"{_PALETTE.bold(_PALETTE.bright_green(prefix))} {message}", flush=True)


def print_warn(message: str, *, prefix: str = "WARN") -> None:
    """输出警告消息"""
    print(f"{_PALETTE.bold(_PALETTE.bright_yellow(prefix))} {message}", flush=True)


def print_error(message: str, *, prefix: str = "FAIL") -> None:
    """输出错误消息到 stderr"""
    eprint(f"{_PALETTE.bold(_PALETTE.bright_red(prefix))} {message}")


def print_divider(char: str = "-", *, title: str = "", stream: TextIO | None = None) -> None:
    """输出一整行分隔线, 可带标题

    标题与分隔符都按终端显示宽度计算 (中文等全角字符占 2 列), 保证整行恰好填满终端宽度。
    标题本身超过终端宽度时按显示宽度截断。
    """
    width = terminal_width(stream)
    char_width = max(1, visible_width(char))
    if title:
        title_text = truncate_visible(f" {title} ", max(0, width))
        title_width = visible_width(title_text)
        # 左右各分一半剩余宽度, 再向下取整到分隔符宽度的整数倍 (余数舍弃, 保证不超宽)
        left = (max(0, width - title_width) // 2) // char_width
        right = (max(0, width - title_width - left * char_width)) // char_width
        line = char * left + title_text + char * right
    else:
        line = char * (width // char_width)
    target = stream if stream is not None else sys.stdout
    print(_PALETTE.dim(line), file=target, flush=True)


def confirm(prompt: str, *, default: bool = False, stream: object | None = None) -> bool:
    """向用户询问是/否

    非 TTY 环境下不等待输入, 直接返回 `default`。
    """
    target = stream if stream is not None else sys.stdin
    if not getattr(target, "isatty", lambda: False)():
        return default
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        try:
            answer = input(f"{prompt} {hint} ").strip().lower()
        except EOFError:
            return default
        if not answer:
            return default
        if answer in ("y", "yes", "是"):
            return True
        if answer in ("n", "no", "否"):
            return False
        print("请输入 y 或 n", flush=True)


def is_tty(stream: object | None = None) -> bool:
    """判断流是否为交互式终端"""
    target = stream if stream is not None else sys.stdout
    return bool(getattr(target, "isatty", lambda: False)())


def env_flag(name: str, default: bool = False) -> bool:
    """读取布尔型环境变量"""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")
