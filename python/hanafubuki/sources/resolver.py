"""解析器：遍历数据源获取清单, 并按用户条件选择制品"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from hanafubuki.core.models import (
    Architecture,
    Artifact,
    ArtifactKind,
    LauncherArtifact,
    LauncherManifest,
    Platform,
    ReleaseCatalog,
    ReleaseVersion,
    is_stable_version,
)
from hanafubuki.sources.catalog import parse_release_catalog
from hanafubuki.sources.definitions import DOWNLOAD_SOURCES, DownloadSource, find_source
from hanafubuki.sources.exceptions import (
    ArtifactUnavailableError,
    CatalogUnavailableError,
    HttpError,
    ManifestError,
    ManifestFormatError,
    ManifestUnavailableError,
)
from hanafubuki.sources.http import fetch_json
from hanafubuki.sources.latest import LauncherCatalog, parse_launcher_catalog, parse_launcher_manifest

DEFAULT_TIMEOUT = 30.0
LATEST = "latest"
"""版本参数的默认值: 选择最新版本"""


@dataclass(frozen=True)
class ResolvedDownload:
    """已选定的安装包制品"""

    artifact: Artifact
    provider: str
    catalog: ReleaseCatalog | None = None


@dataclass(frozen=True)
class ResolvedLauncher:
    """已选定的便携版制品"""

    artifact: LauncherArtifact
    provider: str
    manifest: LauncherManifest | None = None
    catalog: LauncherCatalog | None = None


def _select_sources(source: str | None) -> tuple[DownloadSource, ...]:
    """按用户指定的数据源名称筛选

    - 为空 / "auto" / "all" (默认): ModelScope 优先, 失败时自动回退到 Hugging Face
    - 指定名称 (支持 ms / hf 等别名): 只使用该数据源, 不回退
    """
    if not source or source.strip().lower() in ("auto", "all"):
        return DOWNLOAD_SOURCES
    found = find_source(source)
    if found is None:
        raise ManifestError(f"未知的数据源: {source!r}, 可选: {', '.join(item.name for item in DOWNLOAD_SOURCES)} (或 auto)")
    return (found,)


def _load_first_valid(
    sources: tuple[DownloadSource, ...],
    url_of: Callable[[DownloadSource], str],
    parser: Callable[..., object],
    error_factory: Callable[..., ManifestUnavailableError],
    timeout: float,
    what: str,
) -> tuple[object, DownloadSource]:
    """依次尝试每个数据源, 返回第一个成功的结果; 全部失败时抛出带全部原因的异常"""
    attempts: list[str] = []
    for source in sources:
        url = url_of(source)
        try:
            data, _final_url = fetch_json(url, timeout=timeout)
        except HttpError as exc:
            attempts.append(f"{source.name}: {exc}")
            continue
        try:
            parsed = parser(data, provider=source.name)
        except ManifestFormatError as exc:
            attempts.append(f"{source.name}: {exc}")
            continue
        return parsed, source
    raise error_factory(f"无法从任何数据源获取{what}", attempts=attempts)


def resolve_release_catalog(
    *,
    source: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> ReleaseCatalog:
    """获取并解析安装包发布目录

    Args:
        source: 指定数据源名称; 为空时按优先级自动尝试
        timeout: 单次请求超时秒数
    Returns:
        ReleaseCatalog: 版本按降序排列的目录
    Raises:
        CatalogUnavailableError: 全部数据源失败
        ManifestError: 数据源名称未知
    """
    sources = _select_sources(source)
    catalog, chosen = _load_first_valid(
        sources,
        lambda item: item.catalog_url,
        parse_release_catalog,
        CatalogUnavailableError,
        timeout,
        "安装包发布目录",
    )
    assert isinstance(catalog, ReleaseCatalog)
    return ReleaseCatalog(versions=catalog.versions, provider=chosen.name)


def resolve_launcher_manifest(
    *,
    source: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> LauncherManifest:
    """获取并解析便携版最新版清单

    Raises:
        ManifestUnavailableError: 全部数据源失败
        ManifestError: 数据源名称未知
    """
    sources = _select_sources(source)
    manifest, chosen = _load_first_valid(
        sources,
        lambda item: item.launcher_latest_url,
        parse_launcher_manifest,
        ManifestUnavailableError,
        timeout,
        "便携版清单",
    )
    assert isinstance(manifest, LauncherManifest)
    return LauncherManifest(version=manifest.version, artifacts=manifest.artifacts, provider=chosen.name)


def resolve_launcher_catalog(
    *,
    source: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> LauncherCatalog:
    """获取并解析便携版完整版本目录

    Raises:
        ManifestUnavailableError: 全部数据源失败
        ManifestError: 数据源名称未知
    """
    sources = _select_sources(source)
    catalog, chosen = _load_first_valid(
        sources,
        lambda item: item.launcher_catalog_url,
        parse_launcher_catalog,
        ManifestUnavailableError,
        timeout,
        "便携版版本目录",
    )
    assert isinstance(catalog, LauncherCatalog)
    return LauncherCatalog(versions=catalog.versions, provider=chosen.name)


def resolve_launcher_version(catalog: LauncherCatalog, version: str | None) -> LauncherManifest:
    """把用户输入的版本参数解析为便携版目录中的某个版本

    Raises:
        ArtifactUnavailableError: 版本不存在或格式无效
    """
    if version is None or version.strip().lower() in ("", LATEST):
        latest = catalog.latest
        if latest is None:
            raise ArtifactUnavailableError("便携版目录为空")
        return latest
    wanted = version.strip()
    if wanted.startswith("v") and is_stable_version(wanted[1:]):
        wanted = wanted[1:]
    if not is_stable_version(wanted):
        raise ArtifactUnavailableError(f"无效的版本号: {version!r}, 应形如 0.1.28")
    found = catalog.get(wanted)
    if found is None:
        raise ArtifactUnavailableError(f"便携版 {wanted} 不存在, 可用版本: {', '.join(item.version for item in catalog.versions[:5])} ...")
    return found


def resolve_version(catalog: ReleaseCatalog, version: str | None) -> ReleaseVersion:
    """把用户输入的版本参数解析为目录中的某个版本

    Args:
        catalog: 发布目录
        version: 版本号; None / "latest" / "" 表示最新版
    Returns:
        ReleaseVersion: 匹配的版本
    Raises:
        ArtifactUnavailableError: 版本不存在或格式无效
    """
    if version is None or version.strip().lower() in ("", LATEST):
        latest = catalog.latest
        if latest is None:
            raise ArtifactUnavailableError("发布目录为空")
        return latest
    wanted = version.strip()
    if wanted.startswith("v") and is_stable_version(wanted[1:]):
        wanted = wanted[1:]
    if not is_stable_version(wanted):
        raise ArtifactUnavailableError(f"无效的版本号: {version!r}, 应形如 0.4.25")
    found = catalog.get(wanted)
    if found is None:
        raise ArtifactUnavailableError(f"版本 {wanted} 不存在, 可用版本: {', '.join(item.version for item in catalog.versions[:5])} ...")
    return found


def resolve_installer(
    *,
    version: str | None = None,
    platform: Platform | None = None,
    arch: Architecture | None = None,
    kind: ArtifactKind | None = None,
    source: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    catalog: ReleaseCatalog | None = None,
) -> ResolvedDownload:
    """选择一个安装包制品

    Args:
        version: 版本号; None 表示最新
        platform: 目标平台; None 表示当前主机
        arch: 目标架构; None 表示当前主机
        kind: 制品类型; None 表示该平台的推荐类型 (Windows: nsis)
        source: 数据源名称; None 表示自动
        timeout: 请求超时秒数
        catalog: 已获取的目录, 传入可避免重复请求
    Returns:
        ResolvedDownload: 选定的制品及提供它的数据源
    Raises:
        CatalogUnavailableError: 目录不可用
        ArtifactUnavailableError: 版本或制品不存在
    """
    from hanafubuki.core.platform import default_kind_for, host_platform

    release_catalog = catalog or resolve_release_catalog(source=source, timeout=timeout)
    release = resolve_version(release_catalog, version)

    host = host_platform()
    target_platform: Platform = platform or host.platform
    target_arch: Architecture = arch or host.arch
    target_kind: ArtifactKind = kind or default_kind_for(host.__class__(platform=target_platform, arch=target_arch), "installer")

    artifact = release.find(target_platform, target_arch, target_kind)
    if artifact is None:
        available = ", ".join(item.kind for item in release.artifacts if item.platform == target_platform and item.arch == target_arch) or "无"
        raise ArtifactUnavailableError(f"版本 {release.version} 没有 {target_platform}-{target_arch} 的 {target_kind} 制品 (该目标可用: {available})")
    return ResolvedDownload(artifact=artifact, provider=release_catalog.provider, catalog=release_catalog)


def resolve_launcher(
    *,
    version: str | None = None,
    platform: Platform | None = None,
    arch: Architecture | None = None,
    source: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    catalog: LauncherCatalog | None = None,
) -> ResolvedLauncher:
    """选择一个便携版制品

    未指定版本时只请求 `latest.json` (省一次请求); 指定版本时请求完整目录。

    Raises:
        ManifestUnavailableError: 清单不可用
        ArtifactUnavailableError: 目标没有便携版, 或版本不存在
    """
    from hanafubuki.core.platform import host_platform

    if version is None or version.strip().lower() in ("", LATEST):
        manifest = resolve_launcher_manifest(source=source, timeout=timeout)
        launcher_catalog = None
    else:
        launcher_catalog = catalog or resolve_launcher_catalog(source=source, timeout=timeout)
        manifest = resolve_launcher_version(launcher_catalog, version)

    host = host_platform()
    target_platform: Platform = platform or host.platform
    target_arch: Architecture = arch or host.arch
    artifact = manifest.find(target_platform, target_arch)
    if artifact is None:
        available = ", ".join(item.target for item in manifest.artifacts) or "无"
        raise ArtifactUnavailableError(f"便携版 {manifest.version} 没有 {target_platform}-{target_arch} 目标 (可用: {available})")
    return ResolvedLauncher(artifact=artifact, provider=manifest.provider, manifest=manifest, catalog=launcher_catalog)
