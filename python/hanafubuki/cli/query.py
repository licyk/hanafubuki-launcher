"""查询命令：list / versions / platforms / info"""

from __future__ import annotations

import argparse

from hanafubuki.cli.helpers import (
    add_target_arguments,
    artifact_rows,
    describe_host,
    print_table,
    variant_choice,
)
from hanafubuki.core.models import (
    ARCHITECTURE_LABELS,
    ARTIFACT_KINDS,
    KIND_LABELS,
    KIND_PLATFORMS,
    PLATFORM_LABELS,
    Architecture,
    Artifact,
    ArtifactKind,
    ReleaseCatalog,
    ReleaseVersion,
)
from hanafubuki.core.platform import default_kind_for, host_platform
from hanafubuki.sources import (
    resolve_launcher_catalog,
    resolve_launcher_manifest,
    resolve_release_catalog,
)
from hanafubuki.utils.format import format_size, render_key_values, render_table, to_json
from hanafubuki.utils.term import palette, print_divider, print_error, print_info

LIST_HEADERS = ("版本", "平台", "架构", "类型", "大小", "文件名")


def _artifact_dict(artifact: Artifact) -> dict[str, object]:
    return {
        "version": artifact.version,
        "platform": artifact.platform,
        "arch": artifact.arch,
        "kind": artifact.kind,
        "size": artifact.size,
        "filename": artifact.filename,
        "url": artifact.url,
    }


def _filter_artifacts(
    catalog: ReleaseCatalog,
    *,
    platform: str | None,
    arch: str | None,
    kind: str | None,
    version: str | None,
) -> list[Artifact]:
    result: list[Artifact] = []
    for release in catalog.versions:
        if version and release.version != version.lstrip("v"):
            continue
        for artifact in release.artifacts:
            if platform and artifact.platform != platform:
                continue
            if arch and artifact.arch != arch:
                continue
            if kind and artifact.kind != kind:
                continue
            result.append(artifact)
    return result


def _list_portable_cli(args: argparse.Namespace) -> int:
    """列出便携版目录中的版本/制品"""
    catalog = resolve_launcher_catalog(source=args.source, timeout=args.timeout)
    latest = catalog.latest
    if args.platform or args.arch or args.version:
        selected = [m for m in catalog.versions if (not args.version or m.version == args.version.lstrip("v"))]
    else:
        selected = list(catalog.versions) if args.all else ([latest] if latest else [])

    artifacts = [a for m in selected for a in m.artifacts if (not args.platform or a.platform == args.platform) and (not args.arch or a.arch == args.arch)]
    if args.version and not selected:
        print_error(f"便携版 {args.version} 不存在")
        return 3

    if args.json:
        data = {
            "variant": "portable",
            "provider": catalog.provider,
            "latest": latest.version if latest else None,
            "total_versions": len(catalog.versions),
            "versions": [m.version for m in catalog.versions],
            "artifacts": [{"version": a.version, "platform": a.platform, "arch": a.arch, "filename": a.filename, "url": a.url} for a in artifacts],
        }
        print(to_json(data))
        return 0

    if not artifacts:
        print_error("没有匹配的便携版制品")
        return 3
    if not args.all and len(catalog.versions) > 1 and not args.version:
        print_info(f"最新版 {latest.version if latest else '?'}, 共 {len(catalog.versions)} 个版本 (使用 --all 查看全部版本)")
    print_table(LIST_HEADERS, artifact_rows(artifacts))
    return 0


def list_cli(args: argparse.Namespace) -> int:
    """列出版本/制品 (默认安装包; --variant portable 列便携版)"""
    if args.variant == "portable":
        return _list_portable_cli(args)
    catalog = resolve_release_catalog(source=args.source, timeout=args.timeout)
    artifacts = _filter_artifacts(catalog, platform=args.platform, arch=args.arch, kind=args.kind, version=args.version)

    if args.version and not artifacts:
        print_error(f"版本 {args.version} 不存在或没有匹配的制品")
        return 3

    # 默认折叠: 只显示最新版的全部制品 + 其余版本的一行摘要; --all 显示全部
    latest = catalog.latest
    if args.all:
        shown = artifacts
    else:
        latest_version = latest.version if latest else ""
        shown = [a for a in artifacts if a.version == latest_version]

    if args.json:
        data = {
            "provider": catalog.provider,
            "latest": latest.version if latest else None,
            "total_versions": len(catalog.versions),
            "versions": [release.version for release in catalog.versions],
            "artifacts": [_artifact_dict(a) for a in shown],
        }
        print(to_json(data))
        return 0

    if not shown:
        print_error("没有匹配的制品")
        return 3

    if not args.all and latest is not None and len(catalog.versions) > 1:
        print_info(f"最新版 {latest.version}, 共 {len(catalog.versions)} 个版本 (使用 --all 查看全部版本的制品)")
    print_table(LIST_HEADERS, artifact_rows(shown))
    return 0


def versions_cli(args: argparse.Namespace) -> int:
    """只列出版本号 (默认安装包; --variant portable 列便携版)"""
    if args.variant == "portable":
        catalog = resolve_launcher_catalog(source=args.source, timeout=args.timeout)
        latest = catalog.latest
        if args.json:
            print(
                to_json(
                    {
                        "variant": "portable",
                        "provider": catalog.provider,
                        "latest": latest.version if latest else None,
                        "versions": [m.version for m in catalog.versions],
                    }
                )
            )
            return 0
        for release in catalog.versions:
            marker = palette().green("(latest)") if latest and release.version == latest.version else ""
            targets = len(release.artifacts)
            print(f"{release.version:<10} {targets:>2} 个目标 {marker}".rstrip())
        return 0

    catalog = resolve_release_catalog(source=args.source, timeout=args.timeout)
    if args.json:
        print(to_json({"provider": catalog.provider, "latest": catalog.latest.version if catalog.latest else None, "versions": [r.version for r in catalog.versions]}))
        return 0
    for release in catalog.versions:
        marker = palette().green("(latest)") if catalog.latest and release.version == catalog.latest.version else ""
        count = len(release.artifacts)
        print(f"{release.version:<10} {count:>2} 个制品 {marker}".rstrip())
    return 0


def platforms_cli(args: argparse.Namespace) -> int:
    """列出支持的平台/架构/制品类型矩阵, 以及便携版的当前可用目标"""
    manifest = resolve_launcher_manifest(source=args.source, timeout=args.timeout)
    p = palette()

    if args.json:
        data = {
            "platforms": [
                {
                    "platform": platform,
                    "label": PLATFORM_LABELS[platform],
                    "architectures": [arch for arch in ARCHITECTURE_LABELS if any(k for k in ARTIFACT_KINDS if KIND_PLATFORMS[k] == platform and _kind_arch_supported(k, arch))],
                }
                for platform in PLATFORM_LABELS
            ],
            "kinds": [
                {
                    "kind": kind,
                    "label": KIND_LABELS[kind],
                    "platform": KIND_PLATFORMS[kind],
                    "installable": kind in ("nsis", "msi", "appimage", "deb", "rpm", "dmg"),
                }
                for kind in ARTIFACT_KINDS
            ],
            "portable": {
                "version": manifest.version,
                "targets": [{"platform": a.platform, "arch": a.arch, "filename": a.filename} for a in manifest.artifacts],
            },
        }
        print(to_json(data))
        return 0

    print_divider(title="安装包制品矩阵")
    rows: list[list[str]] = []
    for kind in ARTIFACT_KINDS:
        platform = KIND_PLATFORMS[kind]
        archs = ", ".join(ARCHITECTURE_LABELS[a] for a in ARCHITECTURE_LABELS if _kind_arch_supported(kind, a))
        rows.append([p.cyan(kind), KIND_LABELS[kind], PLATFORM_LABELS[platform], archs])
    print(render_table(("类型", "说明", "平台", "架构"), rows))
    print()
    print_divider(title=f"便携版 (最新 {manifest.version}, 来源 {manifest.provider})")
    rows = [[PLATFORM_LABELS[a.platform], ARCHITECTURE_LABELS[a.arch], a.filename] for a in manifest.artifacts]
    print(render_table(("平台", "架构", "文件名"), rows))
    print()
    print(f"当前主机: {describe_host()}")
    return 0


def _kind_arch_supported(kind: ArtifactKind, arch: Architecture) -> bool:
    # 官方矩阵: windows 只有 x86_64; macos/linux 两种架构都有
    if KIND_PLATFORMS[kind] == "windows":
        return arch == "x86_64"
    return True


def info_cli(args: argparse.Namespace) -> int:
    """显示当前 (或指定) 平台的最新版安装包与便携版信息"""
    host = host_platform()
    target_platform: str = args.platform or host.platform
    target_arch: str = args.arch or host.arch
    kind: str = args.kind or default_kind_for(host.__class__(platform=target_platform, arch=target_arch), "installer")
    catalog = resolve_release_catalog(source=args.source, timeout=args.timeout)
    try:
        manifest = resolve_launcher_manifest(source=args.source, timeout=args.timeout)
    except Exception:
        manifest = None

    release: ReleaseVersion | None = catalog.latest
    installer = release.find(target_platform, target_arch, kind) if release else None  # type: ignore[arg-type]
    portable = manifest.find(target_platform, target_arch) if manifest else None  # type: ignore[arg-type]

    if args.json:
        data = {
            "provider": catalog.provider,
            "host": describe_host(),
            "installer": {"version": release.version, **(_artifact_dict(installer) if installer else {"available": False})} if release else None,
            "portable": (
                {
                    "version": manifest.version,
                    "provider": manifest.provider,
                    **({"platform": portable.platform, "arch": portable.arch, "filename": portable.filename, "url": portable.url} if portable else {"available": False}),
                }
                if manifest
                else None
            ),
        }
        print(to_json(data))
        return 0

    from hanafubuki.core.models import ARCHITECTURE_LABELS as AL
    from hanafubuki.core.models import PLATFORM_LABELS as PL

    print_divider(title=f"最新版本 · 来源 {catalog.provider}")
    print(render_key_values([("平台", f"{PL[target_platform]} ({AL[target_arch]})"), ("最新安装包", release.version if release else "-"), ("最新便携版", manifest.version if manifest else "不可用")]))
    print()
    if installer:
        print_divider(title=f"安装包 {installer.version}")
        size_text = f"{format_size(installer.size)} ({installer.size} 字节)"
        print(render_key_values([("类型", KIND_LABELS[installer.kind]), ("文件", installer.filename), ("大小", size_text), ("下载地址", installer.url)], key_width=10))
    else:
        print_error(f"该平台没有 {KIND_LABELS.get(kind, kind)} 类型的安装包")
    if manifest:
        print()
        print_divider(title=f"便携版 {manifest.version}" + ("" if portable else " (无当前平台目标)"))
        if portable:
            print(render_key_values([("文件", portable.filename), ("下载地址", portable.url)], key_width=10))
    return 0


def register_query(subparsers: argparse._SubParsersAction) -> None:
    """注册查询类子命令"""
    list_p = subparsers.add_parser("list", help="列出版本及制品 (默认安装包, 只显示最新版)")
    list_p.add_argument("--variant", type=variant_choice, default="installer", metavar="TYPE", help="版本类型: installer (安装包, 默认) / portable (便携版)")
    add_target_arguments(list_p, include_version=True)
    list_p.add_argument("--all", action="store_true", help="显示全部版本的制品, 而不只是最新版")
    list_p.set_defaults(func=list_cli)

    versions_p = subparsers.add_parser("versions", help="只列出版本号 (默认安装包)")
    versions_p.add_argument("--variant", type=variant_choice, default="installer", metavar="TYPE", help="版本类型: installer (安装包, 默认) / portable (便携版)")
    versions_p.set_defaults(func=versions_cli)

    platforms_p = subparsers.add_parser("platforms", help="列出支持的平台、架构与制品类型")
    platforms_p.set_defaults(func=platforms_cli)

    info_p = subparsers.add_parser("info", help="显示当前 (或指定) 平台的最新版安装包与便携版信息")
    add_target_arguments(info_p, include_version=False)
    info_p.set_defaults(func=info_cli)
