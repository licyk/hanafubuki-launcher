"""CLI 共享辅助：参数类型、过滤函数、输出"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence

from hanafubuki.core.models import (
    ARCHITECTURE_LABELS,
    ARTIFACT_KINDS,
    KIND_LABELS,
    PLATFORM_LABELS,
    VARIANTS_ALIASES,
    Artifact,
    LauncherArtifact,
)
from hanafubuki.core.platform import host_platform
from hanafubuki.network import ProxyArgumentError, parse_proxy_argument
from hanafubuki.sources.definitions import find_source
from hanafubuki.utils.ansi import strip_ansi
from hanafubuki.utils.format import format_size, render_table, to_json
from hanafubuki.utils.term import palette


def platform_choice(value: str) -> str:
    """平台参数校验 (argparse type)"""
    lowered = value.strip().lower()
    aliases = {"win": "windows", "win32": "windows", "win64": "windows", "mac": "macos", "osx": "macos", "darwin": "macos"}
    lowered = aliases.get(lowered, lowered)
    if lowered not in PLATFORM_LABELS:
        raise argparse.ArgumentTypeError(f"未知平台 {value!r}, 可选: {', '.join(PLATFORM_LABELS)}")
    return lowered


def arch_choice(value: str) -> str:
    """架构参数校验 (argparse type)"""
    lowered = value.strip().lower()
    aliases = {"amd64": "x86_64", "x64": "x86_64", "x86-64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64", "arm": "aarch64"}
    lowered = aliases.get(lowered, lowered)
    if lowered not in ARCHITECTURE_LABELS:
        raise argparse.ArgumentTypeError(f"未知架构 {value!r}, 可选: {', '.join(ARCHITECTURE_LABELS)}")
    return lowered


def kind_choice(value: str) -> str:
    """制品类型参数校验 (argparse type)"""
    lowered = value.strip().lower()
    aliases = {
        "exe": "nsis",
        "setup": "nsis",
        "nsis": "nsis",
        "portable": "portable-zip",
        "zip": "portable-zip",
        "app": "app-tar-gz",
        "tar.gz": "app-tar-gz",
    }
    lowered = aliases.get(lowered, lowered)
    if lowered not in ARTIFACT_KINDS:
        raise argparse.ArgumentTypeError(f"未知制品类型 {value!r}, 可选: {', '.join(ARTIFACT_KINDS)}")
    return lowered


def variant_choice(value: str) -> str:
    """版本类型参数校验 (argparse type)"""
    lowered = value.strip().lower()
    if lowered not in VARIANTS_ALIASES:
        raise argparse.ArgumentTypeError(f"未知版本类型 {value!r}, 可选: installer (安装包), portable (便携版)")
    return VARIANTS_ALIASES[lowered]


def variant_label(variant: str) -> str:
    return "安装包" if variant == "installer" else "便携版"


def source_choice(value: str) -> str:
    """数据源参数校验 (argparse type)

    返回规范化的小写标识: `modelscope` / `huggingface` / `auto`。
    """
    lowered = value.strip().lower()
    if lowered in ("auto", "all"):
        return "auto"
    found = find_source(lowered)
    if found is None:
        raise argparse.ArgumentTypeError(f"未知数据源 {value!r}, 可选: modelscope / huggingface / auto (别名: ms / hf)")
    return "modelscope" if found.name == "ModelScope" else "huggingface"


def proxy_choice(value: str) -> str:
    """代理参数校验 (argparse type)

    返回 "auto" / "off" 或规范化后的代理地址。
    """
    try:
        return str(parse_proxy_argument(value))
    except ProxyArgumentError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def add_target_arguments(parser: argparse.ArgumentParser, *, include_kind: bool = True, include_version: bool = True) -> None:
    """添加平台/架构/类型/版本参数 (多处复用)"""
    host = host_platform()
    if include_version:
        parser.add_argument("--version", dest="version", default=None, metavar="X.Y.Z", help="版本号 (默认: 最新版)")
    parser.add_argument("--platform", type=platform_choice, default=None, metavar="OS", help=f"目标平台 (默认: 当前平台 {host.platform})")
    parser.add_argument("--arch", type=arch_choice, default=None, metavar="ARCH", help=f"目标架构 (默认: 当前架构 {host.arch})")
    if include_kind:
        parser.add_argument("--kind", type=kind_choice, default=None, metavar="KIND", help="制品类型 (默认: 平台推荐类型; Windows: nsis)")


def artifact_rows(artifacts: Iterable[Artifact | LauncherArtifact]) -> list[list[str]]:
    """把制品列表转换为表格行"""
    p = palette()
    rows: list[list[str]] = []
    for artifact in artifacts:
        version = getattr(artifact, "version", "")
        kind = getattr(artifact, "kind", None)
        kind_text = KIND_LABELS.get(kind, kind) if kind else "便携版"
        size = getattr(artifact, "size", None)
        size_text = format_size(size) if size is not None else "-"
        rows.append(
            [
                p.cyan(version) if p.enabled else version,
                PLATFORM_LABELS[artifact.platform],
                ARCHITECTURE_LABELS[artifact.arch],
                kind_text,
                size_text,
                artifact.filename,
            ]
        )
    return rows


def print_table(headers: Sequence[str], rows: Sequence[Sequence[object]], *, json_data: object | None = None, as_json: bool = False) -> None:
    """按需以表格或 JSON 输出"""
    if as_json:
        print(to_json(json_data if json_data is not None else rows))
        return
    print(render_table(headers, rows, aligns=["left"] * (len(headers) - 2) + ["right", "left"]))


def describe_host() -> str:
    host = host_platform()
    return f"{PLATFORM_LABELS[host.platform]} ({host.arch})"


def plain(text: str) -> str:
    return strip_ansi(text)
