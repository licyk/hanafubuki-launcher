"""领域模型

平台 (Platform)、架构 (Architecture)、制品类型 (ArtifactKind) 三者共同决定一个
可下载的构建产物; "版本类型" (Variant) 则是用户视角的二分: 安装包 / 便携版。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Platform = Literal["windows", "macos", "linux"]
"""操作系统平台"""

Architecture = Literal["x86_64", "aarch64"]
"""CPU 架构"""

ArtifactKind = Literal[
    "nsis",
    "msi",
    "dmg",
    "appimage",
    "deb",
    "rpm",
    "app-tar-gz",
    "portable-zip",
]
"""安装包制品的格式类型"""

Variant = Literal["installer", "portable"]
"""版本类型: installer = 安装包, portable = 便携版"""

Channel = Literal["stable"]
"""发布通道 (当前数据源只提供稳定版)"""

PLATFORMS: tuple[Platform, ...] = ("windows", "macos", "linux")
ARCHITECTURES: tuple[Architecture, ...] = ("x86_64", "aarch64")
ARTIFACT_KINDS: tuple[ArtifactKind, ...] = (
    "nsis",
    "msi",
    "dmg",
    "appimage",
    "deb",
    "rpm",
    "app-tar-gz",
    "portable-zip",
)
VARIANTS: tuple[Variant, ...] = ("installer", "portable")

PLATFORM_LABELS: dict[Platform, str] = {
    "windows": "Windows",
    "macos": "macOS",
    "linux": "Linux",
}

ARCHITECTURE_LABELS: dict[Architecture, str] = {
    "x86_64": "x86_64",
    "aarch64": "ARM64",
}

KIND_LABELS: dict[ArtifactKind, str] = {
    "nsis": "NSIS 安装程序",
    "msi": "MSI 安装包",
    "dmg": "DMG 映像",
    "appimage": "AppImage",
    "deb": "DEB 软件包",
    "rpm": "RPM 软件包",
    "app-tar-gz": "应用压缩包 (.app.tar.gz)",
    "portable-zip": "便携版 (.zip)",
}

VARIANT_LABELS: dict[Variant, str] = {
    "installer": "安装包",
    "portable": "便携版",
}

VARIANTS_ALIASES: dict[str, Variant] = {
    "installer": "installer",
    "install": "installer",
    "setup": "installer",
    "安装包": "installer",
    "portable": "portable",
    "zip": "portable",
    "launcher": "portable",
    "便携版": "portable",
}

KIND_SUFFIXES: dict[ArtifactKind, str] = {
    "app-tar-gz": ".app.tar.gz",
    "appimage": ".AppImage",
    "deb": ".deb",
    "dmg": ".dmg",
    "msi": ".msi",
    "nsis": "-setup.exe",
    "portable-zip": "-portable.zip",
    "rpm": ".rpm",
}
"""与 Hanafubuki 官方发布目录一致的文件名后缀"""

KIND_PLATFORMS: dict[ArtifactKind, Platform] = {
    "nsis": "windows",
    "msi": "windows",
    "portable-zip": "windows",
    "dmg": "macos",
    "app-tar-gz": "macos",
    "appimage": "linux",
    "deb": "linux",
    "rpm": "linux",
}
"""每种制品类型所属的平台"""

ARTIFACT_MATRIX: tuple[tuple[Platform, Architecture, ArtifactKind], ...] = (
    ("linux", "aarch64", "appimage"),
    ("linux", "aarch64", "deb"),
    ("linux", "aarch64", "rpm"),
    ("linux", "x86_64", "appimage"),
    ("linux", "x86_64", "deb"),
    ("linux", "x86_64", "rpm"),
    ("macos", "aarch64", "app-tar-gz"),
    ("macos", "aarch64", "dmg"),
    ("macos", "x86_64", "app-tar-gz"),
    ("macos", "x86_64", "dmg"),
    ("windows", "x86_64", "msi"),
    ("windows", "x86_64", "nsis"),
    ("windows", "x86_64", "portable-zip"),
)
"""官方目录中可能出现的目标矩阵 (顺序与官方校验器一致)"""

STABLE_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
"""官方目录使用的稳定版语义化版本格式"""


def parse_semver(version: str) -> tuple[int, int, int]:
    """把 `X.Y.Z` 解析为可比较的整数三元组

    Args:
        version: 形如 `0.4.25` 的版本字符串
    Returns:
        (major, minor, patch)
    Raises:
        ValueError: 版本不是稳定版语义化格式
    """
    if not STABLE_SEMVER.match(version):
        raise ValueError(f"无效的版本号: {version!r}, 应形如 0.4.25")
    major, minor, patch = (int(part) for part in version.split("."))
    return (major, minor, patch)


def is_stable_version(version: str) -> bool:
    """判断版本字符串是否为稳定版语义化格式"""
    return bool(STABLE_SEMVER.match(version))


def compare_semver(left: str, right: str) -> int:
    """比较两个版本号, 左大返回 1, 右大返回 -1, 相等返回 0"""
    left_key = parse_semver(left)
    right_key = parse_semver(right)
    if left_key > right_key:
        return 1
    if left_key < right_key:
        return -1
    return 0


def expected_filename(version: str, platform: Platform, arch: Architecture, kind: ArtifactKind) -> str:
    """按官方命名规则生成制品文件名"""
    return f"Hanafubuki-{version}-{platform}-{arch}{KIND_SUFFIXES[kind]}"


@dataclass(frozen=True)
class Artifact:
    """安装包目录中的一个可下载制品"""

    platform: Platform
    arch: Architecture
    kind: ArtifactKind
    filename: str
    size: int
    url: str
    version: str

    @property
    def target(self) -> str:
        """`<platform>-<arch>-<kind>` 形式的目标标识"""
        return f"{self.platform}-{self.arch}-{self.kind}"


@dataclass(frozen=True)
class ReleaseVersion:
    """某个版本及其全部制品"""

    version: str
    artifacts: tuple[Artifact, ...] = field(default_factory=tuple)

    def find(self, platform: Platform, arch: Architecture, kind: ArtifactKind) -> Artifact | None:
        """查找匹配的制品, 不存在时返回 None"""
        for artifact in self.artifacts:
            if artifact.platform == platform and artifact.arch == arch and artifact.kind == kind:
                return artifact
        return None


@dataclass(frozen=True)
class ReleaseCatalog:
    """完整的安装包发布目录 (`versions.json`)"""

    versions: tuple[ReleaseVersion, ...]
    provider: str = ""

    @property
    def latest(self) -> ReleaseVersion | None:
        """目录中版本号最高的版本 (目录本身按降序排列, 这里做防御性计算)"""
        if not self.versions:
            return None
        return max(self.versions, key=lambda item: parse_semver(item.version))

    def get(self, version: str) -> ReleaseVersion | None:
        """按版本号精确查找"""
        for item in self.versions:
            if item.version == version:
                return item
        return None

    def find_artifact(self, version: str, platform: Platform, arch: Architecture, kind: ArtifactKind) -> Artifact | None:
        """查找指定版本的指定制品"""
        release = self.get(version)
        if release is None:
            return None
        return release.find(platform, arch, kind)


@dataclass(frozen=True)
class LauncherArtifact:
    """便携版 (Launcher) 清单中的一个可下载制品"""

    platform: Platform
    arch: Architecture
    filename: str
    url: str
    version: str
    signature: str = ""

    @property
    def target(self) -> str:
        """`<platform>-<arch>` 形式的目标标识"""
        return f"{self.platform}-{self.arch}"


@dataclass(frozen=True)
class LauncherManifest:
    """便携版清单 (`hanafubuki-launcher/latest.json`)"""

    version: str
    artifacts: tuple[LauncherArtifact, ...] = field(default_factory=tuple)
    provider: str = ""

    def find(self, platform: Platform, arch: Architecture) -> LauncherArtifact | None:
        """查找匹配的便携版制品, 不存在时返回 None"""
        for artifact in self.artifacts:
            if artifact.platform == platform and artifact.arch == arch:
                return artifact
        return None
