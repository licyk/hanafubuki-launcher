"""下载层异常"""

from __future__ import annotations


class DownloadError(RuntimeError):
    """下载失败"""


class DownloadInterruptedError(DownloadError):
    """用户中断 (Ctrl+C) 或连接中断; 已下载部分保留在 `.part` 文件中"""


class ChecksumMismatchError(DownloadError):
    """下载内容与期望哈希不符"""

    def __init__(self, path: str, expected: str, actual: str) -> None:
        super().__init__(f"文件 {path} 校验失败: 期望 {expected}, 实际 {actual}")
        self.path = path
        self.expected = expected
        self.actual = actual


class InsufficientSpaceError(DownloadError):
    """目标磁盘剩余空间不足"""
