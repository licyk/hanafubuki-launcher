"""最新版指针清单解析

- 安装包 `latest.json`: `{version, platforms: {"<platform>-<arch>-<kind>": {signature, url}}}`
- 便携版 `hanafubuki-launcher/latest.json`: `{version, platforms: {"<platform>": {"<arch>": {signature, url}}}}`
- 便携版 `hanafubuki-launcher/versions.json`: `{"versions": [latest.json 格式的条目, ...]}`, 按版本降序
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import TypeGuard
from urllib.parse import unquote, urlparse

from hanafubuki.core.models import (
    Architecture,
    ArtifactKind,
    LauncherArtifact,
    LauncherManifest,
    Platform,
    compare_semver,
    is_stable_version,
    parse_semver,
)
from hanafubuki.sources.exceptions import ManifestFormatError

_TOP_KEYS = {"platforms", "version"}
_PLATFORM_KEYS = {"signature", "url"}
_CATALOG_KEYS = {"versions"}
_CATALOG_ENTRY_KEYS = {"platforms", "version"}
MAX_SIGNATURE_LENGTH = 64 * 1024
MAX_CATALOG_VERSIONS = 256


@dataclass(frozen=True)
class LauncherCatalog:
    """便携版完整版本目录 (`hanafubuki-launcher/versions.json`)"""

    versions: tuple[LauncherManifest, ...]
    provider: str = ""

    @property
    def latest(self) -> LauncherManifest | None:
        """版本号最高的版本 (目录本身按降序排列, 这里做防御性计算)"""
        if not self.versions:
            return None
        return max(self.versions, key=lambda item: parse_semver(item.version))

    def get(self, version: str) -> LauncherManifest | None:
        """按版本号精确查找"""
        for item in self.versions:
            if item.version == version:
                return item
        return None


LAUNCHER_TARGETS: tuple[tuple[Platform, Architecture, str], ...] = (
    ("linux", "aarch64", "hanafubuki-launcher-linux-aarch64.tar.gz"),
    ("linux", "x86_64", "hanafubuki-launcher-linux-x86_64.tar.gz"),
    ("macos", "aarch64", "hanafubuki-launcher-macos-aarch64.tar.gz"),
    ("macos", "x86_64", "hanafubuki-launcher-macos-x86_64.tar.gz"),
    ("windows", "x86_64", "hanafubuki-launcher-windows-x86_64.zip"),
)
"""便携版 (Launcher) 官方目标矩阵"""

LATEST_PLATFORM_KEYS: tuple[str, ...] = (
    "darwin-aarch64",
    "darwin-x86_64",
    "linux-aarch64-appimage",
    "linux-x86_64-appimage",
    "windows-x86_64-nsis",
)
"""安装包 latest.json 中可能出现的目标键"""

_LATEST_KEY_PARTS: dict[str, tuple[Platform, Architecture, ArtifactKind]] = {
    "darwin-aarch64": ("macos", "aarch64", "app-tar-gz"),
    "darwin-x86_64": ("macos", "x86_64", "app-tar-gz"),
    "linux-aarch64-appimage": ("linux", "aarch64", "appimage"),
    "linux-x86_64-appimage": ("linux", "x86_64", "appimage"),
    "windows-x86_64-nsis": ("windows", "x86_64", "nsis"),
}


def _is_record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _validate_https_url(url: object, provider: str) -> str:
    if not isinstance(url, str) or not url:
        raise ManifestFormatError("清单 URL 为空", provider=provider)
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ManifestFormatError(f"清单 URL 必须使用 https: {url!r}", provider=provider)
    return url


def _parse_signature(signature: object, provider: str) -> str:
    if not isinstance(signature, str) or len(signature) > MAX_SIGNATURE_LENGTH or any(ch.isspace() for ch in signature):
        raise ManifestFormatError("清单签名字段不合法", provider=provider)
    if signature:
        try:
            base64.b64decode(signature, validate=True)
        except (ValueError, TypeError) as exc:
            raise ManifestFormatError("清单签名不是有效的 base64", provider=provider) from exc
    return signature


def _parse_platform_entry(value: object, provider: str) -> tuple[str, str]:
    """解析 `{signature, url}` 条目, 返回 (signature, url)"""
    if not _is_record(value) or set(value.keys()) != _PLATFORM_KEYS:
        raise ManifestFormatError("平台条目必须只包含 signature 和 url", provider=provider)
    record: dict[str, object] = value
    return _parse_signature(record["signature"], provider), _validate_https_url(record["url"], provider)


def parse_latest_manifest(value: object, *, provider: str = "") -> tuple[str, dict[str, tuple[str, str]]]:
    """解析安装包 `latest.json`

    Returns:
        (版本号, {目标键: (signature, url)})
    Raises:
        ManifestFormatError: 内容不符合官方格式
    """
    if not _is_record(value) or set(value.keys()) != _TOP_KEYS:
        raise ManifestFormatError("latest.json 顶层字段不合法", provider=provider)
    root: dict[str, object] = value
    version = root["version"]
    platforms = root["platforms"]
    if not isinstance(version, str) or not is_stable_version(version) or not _is_record(platforms):
        raise ManifestFormatError("latest.json 的版本或平台表不合法", provider=provider)
    unknown = set(platforms.keys()) - set(LATEST_PLATFORM_KEYS)
    if unknown:
        raise ManifestFormatError(f"latest.json 含未知平台键: {sorted(unknown)}", provider=provider)

    parsed: dict[str, tuple[str, str]] = {}
    for key, entry in platforms.items():
        parsed[str(key)] = _parse_platform_entry(entry, provider)
    return version, parsed


def parse_launcher_manifest(value: object, *, provider: str = "") -> LauncherManifest:
    """解析便携版 `hanafubuki-launcher/latest.json`

    Returns:
        LauncherManifest: 便携版清单 (最新版本及其制品)
    Raises:
        ManifestFormatError: 内容不符合官方格式
    """
    if not _is_record(value) or set(value.keys()) != _TOP_KEYS:
        raise ManifestFormatError("便携版清单顶层字段不合法", provider=provider)
    return _parse_launcher_entry(value, provider=provider)


def _parse_launcher_entry(value: dict[str, object], *, provider: str) -> LauncherManifest:
    """解析单个便携版版本条目 `{version, platforms}`

    `latest.json` 整体就是一个条目; `versions.json` 的每个元素也是同样格式。
    """
    version = value["version"]
    platforms = value["platforms"]
    if not isinstance(version, str) or not is_stable_version(version) or not _is_record(platforms):
        raise ManifestFormatError("便携版清单的版本或平台表不合法", provider=provider)

    known_platforms = {target[0] for target in LAUNCHER_TARGETS}
    for platform_name, architectures in platforms.items():
        if platform_name not in known_platforms or not _is_record(architectures):
            raise ManifestFormatError(f"便携版清单含未知平台: {platform_name!r}", provider=provider)
        allowed = {target[1] for target in LAUNCHER_TARGETS if target[0] == platform_name}
        if not set(architectures.keys()) <= allowed:
            raise ManifestFormatError(f"便携版清单平台 {platform_name} 含未知架构: {sorted(architectures.keys())}", provider=provider)

    artifacts: list[LauncherArtifact] = []
    for platform, arch, filename in LAUNCHER_TARGETS:
        # 前面的校验循环已保证每个平台条的值都是 dict
        platform_entry = platforms.get(platform)
        entry = platform_entry.get(arch) if _is_record(platform_entry) else None
        if entry is None:
            continue
        signature, url = _parse_platform_entry(entry, provider)
        if not signature:
            raise ManifestFormatError(f"便携版制品 {filename} 缺少签名", provider=provider)
        if filename not in unquote(url):
            raise ManifestFormatError(f"便携版 URL 不包含文件名 {filename!r}: {url!r}", provider=provider)
        artifacts.append(LauncherArtifact(platform=platform, arch=arch, filename=filename, url=url, version=version, signature=signature))

    return LauncherManifest(version=version, artifacts=tuple(artifacts), provider=provider)


def parse_launcher_catalog(value: object, *, provider: str = "") -> LauncherCatalog:
    """解析便携版完整版本目录 `hanafubuki-launcher/versions.json`

    格式: `{"versions": [{"version": "0.1.28", "platforms": {...}}, ...]}`, 按版本降序。
    与安装包目录不同, 顶层没有 `schemaVersion` / `product`, 每个版本也没有 `size`。

    Returns:
        LauncherCatalog
    Raises:
        ManifestFormatError: 内容不符合官方格式
    """
    if not _is_record(value) or set(value.keys()) != _CATALOG_KEYS:
        raise ManifestFormatError("便携版目录顶层字段不合法", provider=provider)
    versions_raw = value["versions"]
    if not isinstance(versions_raw, list) or not versions_raw or len(versions_raw) > MAX_CATALOG_VERSIONS:
        raise ManifestFormatError("便携版目录的版本列表为空或过长", provider=provider)

    manifests: list[LauncherManifest] = []
    for item in versions_raw:
        if not _is_record(item) or set(item.keys()) != _CATALOG_ENTRY_KEYS:
            raise ManifestFormatError("便携版目录的版本条目字段不合法", provider=provider)
        manifests.append(_parse_launcher_entry(item, provider=provider))

    numbers = [m.version for m in manifests]
    if len(set(numbers)) != len(numbers):
        raise ManifestFormatError("便携版目录存在重复版本号", provider=provider)
    for index in range(1, len(manifests)):
        if compare_semver(manifests[index - 1].version, manifests[index].version) <= 0:
            raise ManifestFormatError(
                f"便携版目录未按降序排列: {manifests[index - 1].version} -> {manifests[index].version}",
                provider=provider,
            )
    return LauncherCatalog(versions=tuple(manifests), provider=provider)
