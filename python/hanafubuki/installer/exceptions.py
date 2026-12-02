"""安装层异常"""

from __future__ import annotations


class InstallError(RuntimeError):
    """安装层错误基类"""


class UnsupportedArchiveError(InstallError):
    """压缩包格式或安装类型不受支持"""


class ExtractError(InstallError):
    """解压失败"""


class InstallerFailedError(InstallError):
    """安装程序返回非零退出码"""

    def __init__(self, message: str, *, returncode: int) -> None:
        super().__init__(message)
        self.returncode = returncode
