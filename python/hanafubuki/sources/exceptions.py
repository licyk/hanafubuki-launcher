"""数据源层异常"""

from __future__ import annotations


class SourceError(RuntimeError):
    """数据源层错误基类"""


class ManifestError(SourceError):
    """清单相关错误基类 (格式错误、不可用、参数无效)"""


class HttpError(SourceError):
    """HTTP 请求失败 (网络错误、超时、非 2xx 状态码)"""

    def __init__(self, message: str, *, url: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.url = url
        self.status = status


class ManifestFormatError(ManifestError):
    """清单内容不符合官方格式"""

    def __init__(self, message: str, *, provider: str = "") -> None:
        super().__init__(message)
        self.provider = provider


class ManifestUnavailableError(ManifestError):
    """所有配置的数据源都无法提供清单"""

    def __init__(self, message: str, *, attempts: list[str] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []

    def describe_attempts(self) -> str:
        """把每个数据源的失败原因拼成多行文本"""
        if not self.attempts:
            return ""
        return "\n".join(f"  - {item}" for item in self.attempts)


class CatalogUnavailableError(ManifestUnavailableError):
    """安装包发布目录不可用"""


class ArtifactUnavailableError(ManifestError):
    """清单可用, 但其中没有请求的目标制品"""
