"""安装包发布目录 (`versions.json`) 解析

校验规则对齐官方站点 `parseReleaseCatalog`: 固定顶层键、稳定版语义化版本、
版本降序且不重复、制品必须命中官方目标矩阵且文件名符合命名规则。
"""

from __future__ import annotations

from typing import TypeGuard
from urllib.parse import unquote, urlparse

from hanafubuki.core.models import (
    ARTIFACT_MATRIX,
    Architecture,
    Artifact,
    ArtifactKind,
    Platform,
    ReleaseCatalog,
    ReleaseVersion,
    compare_semver,
    expected_filename,
    is_stable_version,
)
from hanafubuki.sources.exceptions import ManifestFormatError

PRODUCT_IDENTIFIER = "org.licyk.hanafubuki"
PRODUCT_NAME = "Hanafubuki"
SCHEMA_VERSION = 1
MAX_VERSIONS = 256

_TOP_KEYS = {"product", "schemaVersion", "versions"}
_PRODUCT_KEYS = {"identifier", "name"}
_VERSION_KEYS = {"artifacts", "version"}
_ARTIFACT_KEYS = {"arch", "filename", "kind", "platform", "size", "url"}


def _is_record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict) and not isinstance(value, list)


def _has_exact_keys(value: dict[str, object], expected: set[str]) -> bool:
    return set(value.keys()) == expected


def _matrix_index(value: dict[str, object]) -> int:
    """返回制品在官方矩阵中的下标, 不在矩阵中返回 -1"""
    for index, (platform, arch, kind) in enumerate(ARTIFACT_MATRIX):
        if value.get("platform") == platform and value.get("arch") == arch and value.get("kind") == kind:
            return index
    return -1


def _validate_url(url: str, filename: str, provider: str) -> str:
    if not isinstance(url, str) or not url:
        raise ManifestFormatError("制品 URL 为空", provider=provider)
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ManifestFormatError(f"制品 URL 必须使用 https: {url!r}", provider=provider)
    if parsed.fragment:
        raise ManifestFormatError(f"制品 URL 不能包含片段: {url!r}", provider=provider)
    # 镜像站可能把文件路径放在查询参数里 (ModelScope 的 FilePath), 所以对整段 URL 解码后比对
    if filename not in unquote(url):
        raise ManifestFormatError(f"制品 URL 不包含文件名 {filename!r}: {url!r}", provider=provider)
    return url


def _parse_artifact(
    value: object,
    version: str,
    expected: tuple[Platform, Architecture, ArtifactKind],
    provider: str,
) -> Artifact:
    if not _is_record(value) or not _has_exact_keys(value, _ARTIFACT_KEYS):
        raise ManifestFormatError(f"版本 {version} 的制品字段不合法", provider=provider)

    platform, arch, kind = expected
    filename = expected_filename(version, platform, arch, kind)
    record: dict[str, object] = value
    size = record["size"]
    if record["platform"] != platform or record["arch"] != arch or record["kind"] != kind or record["filename"] != filename or isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ManifestFormatError(f"版本 {version} 的制品 {filename} 元数据不匹配", provider=provider)

    url = _validate_url(str(record["url"]), filename, provider)
    return Artifact(
        platform=platform,
        arch=arch,
        kind=kind,
        filename=filename,
        size=size,
        url=url,
        version=version,
    )


def _parse_version(value: object, provider: str) -> ReleaseVersion:
    if not _is_record(value) or not _has_exact_keys(value, _VERSION_KEYS):
        raise ManifestFormatError("版本条目字段不合法", provider=provider)
    record: dict[str, object] = value
    version = record["version"]
    raw_artifacts = record["artifacts"]
    if not isinstance(version, str) or not is_stable_version(version) or not isinstance(raw_artifacts, list):
        raise ManifestFormatError(f"版本条目不合法: {version!r}", provider=provider)

    indexes = [_matrix_index(item if _is_record(item) else {}) for item in raw_artifacts]
    for position, index in enumerate(indexes):
        if index < 0 or (position > 0 and index <= indexes[position - 1]):
            raise ManifestFormatError(f"版本 {version} 的制品列表不满足矩阵顺序或含未知目标", provider=provider)

    artifacts = tuple(_parse_artifact(item, version, ARTIFACT_MATRIX[index], provider) for item, index in zip(raw_artifacts, indexes, strict=True))
    return ReleaseVersion(version=version, artifacts=artifacts)


def parse_release_catalog(value: object, *, provider: str = "") -> ReleaseCatalog:
    """解析并校验 `versions.json` 的内容

    Args:
        value: `json.loads` 得到的对象
        provider: 数据源名称, 仅用于错误信息
    Returns:
        ReleaseCatalog: 版本按降序排列的发布目录
    Raises:
        ManifestFormatError: 内容不符合官方格式
    """
    if not _is_record(value) or not _has_exact_keys(value, _TOP_KEYS):
        raise ManifestFormatError("发布目录顶层字段不合法", provider=provider)
    root: dict[str, object] = value
    product = root["product"]
    versions_raw = root["versions"]
    if (
        root["schemaVersion"] != SCHEMA_VERSION
        or not _is_record(product)
        or not _has_exact_keys(product, _PRODUCT_KEYS)
        or product["name"] != PRODUCT_NAME
        or product["identifier"] != PRODUCT_IDENTIFIER
        or not isinstance(versions_raw, list)
        or not versions_raw
        or len(versions_raw) > MAX_VERSIONS
    ):
        raise ManifestFormatError("发布目录的产品标识或版本列表不合法", provider=provider)

    versions = tuple(_parse_version(item, provider) for item in versions_raw)
    version_numbers = [item.version for item in versions]
    if len(set(version_numbers)) != len(version_numbers):
        raise ManifestFormatError("发布目录存在重复版本号", provider=provider)
    for index in range(1, len(versions)):
        if compare_semver(versions[index - 1].version, versions[index].version) <= 0:
            raise ManifestFormatError(f"发布目录未按降序排列: {versions[index - 1].version} -> {versions[index].version}", provider=provider)

    return ReleaseCatalog(versions=versions, provider=provider)
