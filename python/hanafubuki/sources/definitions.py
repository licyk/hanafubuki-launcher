"""下载源定义

与 Hanafubuki 官方站点 `site/src/lib/download.ts` 中的 DOWNLOAD_SOURCES /
LAUNCHER_SOURCES 保持一致。安装包有完整版本目录 (versions.json) 和最新版指针
(latest.json); 便携版 (Launcher) 只提供最新版指针。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DownloadSource:
    """一个清单数据源"""

    name: str
    """显示名称"""
    catalog_url: str
    """安装包完整版本目录 URL"""
    latest_url: str
    """安装包最新版指针 URL"""
    launcher_catalog_url: str
    """便携版完整版本目录 URL"""
    launcher_latest_url: str
    """便携版最新版指针 URL"""


DOWNLOAD_SOURCES: tuple[DownloadSource, ...] = (
    DownloadSource(
        name="ModelScope",
        catalog_url="https://modelscope.cn/models/licyks/sd-webui-all-in-one/resolve/master/hanafubuki/versions.json",
        latest_url="https://modelscope.cn/models/licyks/sd-webui-all-in-one/resolve/master/hanafubuki/latest.json",
        launcher_catalog_url="https://modelscope.cn/models/licyks/sd-webui-all-in-one/resolve/master/hanafubuki-launcher/versions.json",
        launcher_latest_url="https://modelscope.cn/models/licyks/sd-webui-all-in-one/resolve/master/hanafubuki-launcher/latest.json",
    ),
    DownloadSource(
        name="Hugging Face",
        catalog_url="https://huggingface.co/licyk/sd-webui-all-in-one/resolve/main/hanafubuki/versions.json",
        latest_url="https://huggingface.co/licyk/sd-webui-all-in-one/resolve/main/hanafubuki/latest.json",
        launcher_catalog_url="https://huggingface.co/licyk/sd-webui-all-in-one/resolve/main/hanafubuki-launcher/versions.json",
        launcher_latest_url="https://huggingface.co/licyk/sd-webui-all-in-one/resolve/main/hanafubuki-launcher/latest.json",
    ),
)
"""安装包数据源, 按优先级排列"""

DEFAULT_SOURCE = "auto"
"""`--source` 未指定时的取值: ModelScope 优先, 失败时自动回退到 Hugging Face"""

SOURCE_ALIASES: dict[str, str] = {
    "modelscope": "ModelScope",
    "model-scope": "ModelScope",
    "model_scope": "ModelScope",
    "ms": "ModelScope",
    "魔搭": "ModelScope",
    "huggingface": "Hugging Face",
    "hugging-face": "Hugging Face",
    "hugging_face": "Hugging Face",
    "hf": "Hugging Face",
}
"""数据源别名 (键为小写) -> 规范名称"""

LAUNCHER_SOURCES: tuple[DownloadSource, ...] = DOWNLOAD_SOURCES
"""便携版数据源; 与安装包共用同一组仓库, 只有 latest 指针"""


def source_names() -> tuple[str, ...]:
    """返回全部数据源名称"""
    return tuple(source.name for source in DOWNLOAD_SOURCES)


def find_source(name: str) -> DownloadSource | None:
    """按名称或别名查找数据源 (不区分大小写), 不存在时返回 None

    支持的别名见 `SOURCE_ALIASES`, 例如 `ms` / `hf`。
    """
    lowered = name.strip().lower()
    canonical = SOURCE_ALIASES.get(lowered, lowered).lower()
    for source in DOWNLOAD_SOURCES:
        if source.name.lower() == canonical:
            return source
    return None


def canonical_source_name(name: str) -> str:
    """返回数据源的规范显示名称; 未知时原样返回"""
    found = find_source(name)
    return found.name if found else name
