"""标准库实现的终端进度条

设计目标:
- 单行刷新 (`\\r` + 清行), 不依赖第三方库
- 支持未知总大小 (只显示已下载量与速度)
- 速度使用指数移动平均, 避免抖动
- 可通过 `disable` 完全关闭, 用于非 TTY 或 `--no-progress`
- 作为上下文管理器使用, 退出时输出最终状态并换行
"""

from __future__ import annotations

import sys
import threading
import time
from typing import TextIO

from hanafubuki.utils.ansi import AnsiPalette, truncate_visible, visible_width
from hanafubuki.utils.format import format_duration, format_size, format_speed

_LOCK = threading.Lock()


class ProgressBar:
    """单行终端进度条

    Examples:
        with ProgressBar(total=1024, desc="下载") as bar:
            for chunk in stream:
                bar.update(len(chunk))
    """

    def __init__(
        self,
        total: int | None = None,
        *,
        desc: str = "",
        unit: str = "B",
        unit_is_bytes: bool = True,
        disable: bool = False,
        file: TextIO | None = None,
        min_interval: float = 0.1,
        ncols: int | None = None,
        color: bool | None = None,
        bar_chars: tuple[str, str] = ("█", "░"),
        smoothing: float = 0.3,
    ) -> None:
        self.total = total
        self.desc = desc
        self.unit = unit
        self.unit_is_bytes = unit_is_bytes
        self.file = file if file is not None else sys.stdout
        self.min_interval = min_interval
        self.ncols = ncols
        self.bar_chars = bar_chars
        self.smoothing = max(0.0, min(float(smoothing), 1.0))
        self.palette = AnsiPalette(enabled=(AnsiPalette().enabled if color is None else color))
        self.disable = disable or not getattr(self.file, "isatty", lambda: False)()

        self.n = 0
        self.start_time = time.monotonic()
        self._last_refresh = 0.0
        self._last_rate_n = 0
        self._last_rate_t = self.start_time
        self._ema_rate: float | None = None
        self._closed = False
        self._postfix = ""

    # ------------------------------------------------------------------ 公共 API
    def update(self, n: int = 1) -> None:
        """增加进度"""
        self.n += n
        if self.disable:
            return
        now = time.monotonic()
        if now - self._last_refresh >= self.min_interval or self._is_done():
            self.refresh()

    def refresh(self) -> None:
        """立即重绘"""
        if self.disable or self._closed:
            return
        with _LOCK:
            self._render()
            self._last_refresh = time.monotonic()

    def set_description(self, desc: str) -> None:
        """更新描述文字"""
        self.desc = desc
        self.refresh()

    def set_postfix(self, text: str) -> None:
        """更新尾部附加文字"""
        self._postfix = text
        self.refresh()

    def set_total(self, total: int | None) -> None:
        """更新总大小 (例如服务器在重定向后才给出 Content-Length)"""
        self.total = total
        self.refresh()

    def close(self, *, leave: bool = True) -> None:
        """结束进度条; `leave=True` 时保留最终一行并换行"""
        if self._closed:
            return
        self._closed = True
        if self.disable:
            return
        with _LOCK:
            self._render()
            if leave:
                self.file.write("\n")
            else:
                self.file.write("\r\033[K")
            self.file.flush()

    def __enter__(self) -> ProgressBar:
        self.refresh()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # ------------------------------------------------------------------ 内部
    def _is_done(self) -> bool:
        return self.total is not None and self.total > 0 and self.n >= self.total

    def _rate(self, now: float) -> float:
        elapsed = now - self.start_time
        average = self.n / elapsed if elapsed > 0 else 0.0
        delta_n = self.n - self._last_rate_n
        delta_t = now - self._last_rate_t
        if delta_n > 0 and delta_t > 0:
            instant = delta_n / delta_t
            if self._ema_rate is None:
                self._ema_rate = instant
            else:
                self._ema_rate = self.smoothing * instant + (1 - self.smoothing) * self._ema_rate
            self._last_rate_n = self.n
            self._last_rate_t = now
        if self.smoothing <= 0 or self._ema_rate is None:
            return average
        return self._ema_rate

    def _format_amount(self, value: float) -> str:
        if self.unit_is_bytes:
            return format_size(value)
        return f"{int(value)}{self.unit}"

    def _render(self) -> None:
        now = time.monotonic()
        elapsed = now - self.start_time
        rate = self._rate(now)
        width = self.ncols or 80
        try:
            import shutil

            if self.ncols is None and getattr(self.file, "isatty", lambda: False)():
                width = max(20, shutil.get_terminal_size(fallback=(80, 20)).columns)
        except Exception:
            width = 80

        if self.total and self.total > 0:
            ratio = max(0.0, min(self.n / self.total, 1.0))
            percent = int(ratio * 100)
            remaining = (self.total - self.n) / rate if rate > 0 else None
            remaining_text = format_duration(remaining) if remaining is not None else "?"
            rate_text = format_speed(rate) if self.unit_is_bytes else f"{rate:.1f}{self.unit}/s"
            tail = f"{self._format_amount(self.n)}/{self._format_amount(self.total)} [{format_duration(elapsed)}<{remaining_text}, {rate_text}]"
            head = f"{self.desc + ': ' if self.desc else ''}{percent:3d}%|"
            fixed = visible_width(head) + 1 + visible_width(tail) + 1
            bar_len = max(4, width - fixed)
            filled = int(bar_len * ratio)
            bar = self.bar_chars[0] * filled + self.bar_chars[1] * (bar_len - filled)
            bar = self.palette.green(bar)
            line = f"{head}{bar}| {tail}"
        else:
            line = f"{self.desc + ': ' if self.desc else ''}{self._format_amount(self.n)} [{format_duration(elapsed)}, {format_speed(rate)}]"
        if self._postfix:
            line = f"{line} {self._postfix}"
        line = truncate_visible(line, width)
        self.file.write("\r\033[K" + line)
        self.file.flush()


class MultiStageProgress:
    """顺序多阶段进度条 (下载 -> 校验 -> 解压), 共用一行"""

    def __init__(self, *, disable: bool = False, file: TextIO | None = None) -> None:
        self.disable = disable
        self.file = file
        self._bar: ProgressBar | None = None

    def stage(self, desc: str, total: int | None = None) -> ProgressBar:
        """开始一个新阶段, 返回该阶段的进度条"""
        if self._bar is not None and not self._bar._closed:
            self._bar.close()
        self._bar = ProgressBar(total=total, desc=desc, disable=self.disable, file=self.file)
        return self._bar
