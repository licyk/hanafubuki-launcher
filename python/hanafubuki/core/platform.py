"""当前主机平台检测与默认选择逻辑"""

from __future__ import annotations

import platform as _platform
import sys
from dataclasses import dataclass

from hanafubuki.core.models import (
    VARIANT_LABELS,
    Architecture,
    ArtifactKind,
    Platform,
    Variant,
)


class UnsupportedPlatformError(RuntimeError):
    """当前主机平台或架构不受支持"""


@dataclass(frozen=True)
class HostPlatform:
    """当前主机的平台与架构"""

    platform: Platform
    arch: Architecture

    @property
    def label(self) -> str:
        return f"{self.platform}-{self.arch}"


_ARM_PATTERNS = ("arm64", "aarch64", "armv8", "armv9")


def _is_arm(machine: str) -> bool:
    value = machine.lower()
    return value.startswith(("aarch64", "arm64")) or value in _ARM_PATTERNS


def host_platform() -> HostPlatform:
    """检测当前主机平台

    Returns:
        HostPlatform: 当前系统的平台与架构
    Raises:
        UnsupportedPlatformError: 系统或架构不在支持列表内
    """
    system = sys.platform
    if system.startswith("win"):
        os_name: Platform = "windows"
    elif system == "darwin":
        os_name = "macos"
    elif system.startswith("linux"):
        os_name = "linux"
    else:
        raise UnsupportedPlatformError(f"不支持的操作系统: {system!r} (_platform.system={_platform.system()!r})")

    machine = _platform.machine() or ""
    machine_lower = machine.lower()
    if machine_lower in ("x86_64", "amd64", "x64", "intel64", "intel"):
        arch: Architecture = "x86_64"
    elif _is_arm(machine_lower):
        arch = "aarch64"
    else:
        raise UnsupportedPlatformError(f"不支持的 CPU 架构: {machine!r} (platform={os_name})")

    return HostPlatform(platform=os_name, arch=arch)


def default_kind_for(host: HostPlatform, variant: Variant) -> ArtifactKind:
    """给出某平台在指定版本类型下推荐的制品类型

    安装包: Windows -> nsis, macOS -> dmg, Linux -> appimage
    便携版: 固定为 portable-zip (当前只有 Windows 提供)
    """
    if variant == "portable":
        return "portable-zip"
    if host.platform == "windows":
        return "nsis"
    if host.platform == "macos":
        return "dmg"
    return "appimage"


def detect_current_platform() -> str:
    """返回当前平台的可读描述, 供 CLI 帮助与诊断输出使用"""
    host = host_platform()
    return host.label


def describe_variant(variant: Variant) -> str:
    """返回版本类型的中文标签"""
    return VARIANT_LABELS[variant]
