"""下载命令"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hanafubuki.cli.helpers import add_target_arguments, variant_choice
from hanafubuki.core.models import ARCHITECTURE_LABELS, KIND_LABELS, PLATFORM_LABELS
from hanafubuki.core.platform import host_platform
from hanafubuki.downloader import DownloadOptions, download_file
from hanafubuki.installer import InstallOptions, extract_archive, find_executable, run_installer, supported_install_kinds
from hanafubuki.sources import resolve_installer, resolve_launcher
from hanafubuki.utils.format import format_duration, format_size
from hanafubuki.utils.term import confirm, print_error, print_info, print_success, print_warn


def _dest_dir(args: argparse.Namespace, variant: str) -> Path:
    if args.dest:
        return Path(args.dest).expanduser()
    folder = "Hanafubuki" if variant == "installer" else "Hanafubuki-Portable"
    if sys.platform.startswith("win"):
        base = Path.home() / "Downloads"
        if not base.is_dir():
            base = Path.home()
        return base / folder
    if sys.platform == "darwin":
        return Path.home() / "Downloads" / folder
    return Path.home() / "Downloads" / folder


def _resolve_variant(args: argparse.Namespace) -> str:
    return args.variant


def download_cli(args: argparse.Namespace) -> int:
    """执行下载"""
    variant = _resolve_variant(args)
    dest_dir = _dest_dir(args, variant)
    host = host_platform()
    target_platform = args.platform or host.platform
    target_arch = args.arch or host.arch

    # ---- 解析制品
    if variant == "portable":
        # 未指定版本时只请求 latest.json; 指定版本时自动请求完整目录
        resolved = resolve_launcher(version=args.version, platform=target_platform, arch=target_arch, source=args.source, timeout=args.timeout)
        artifact = resolved.artifact
        # 便携版 Launcher 启动时会自动更新到最新版, 下载旧版本没有实际意义;
        # 各版本同名也不构成问题, 因此始终保留官方文件名
        filename = artifact.filename
        url = artifact.url
        size = None
        kind = "portable-zip"
        version = artifact.version
    else:
        resolved = resolve_installer(
            version=args.version,
            platform=target_platform,
            arch=target_arch,
            kind=args.kind,
            source=args.source,
            timeout=args.timeout,
        )
        artifact = resolved.artifact
        filename = artifact.filename
        url = artifact.url
        size = artifact.size
        kind = artifact.kind
        version = artifact.version

    print_divider_safe(f"{variant_label(variant)} {version} · {PLATFORM_LABELS[target_platform]} · {ARCHITECTURE_LABELS[target_arch]}")
    print_info(f"文件: {filename}")
    print_info(f"大小: {format_size(size) if size else '未知'}")
    print_info(f"来源: {resolved.provider}")
    print_info(f"保存: {dest_dir}")

    # ---- 下载
    options = DownloadOptions(
        dest_dir=dest_dir,
        filename=filename,
        overwrite=args.overwrite,
        progress=not args.no_progress,
        expected_size=size,
        timeout=args.timeout,
    )
    try:
        result = download_file(url, options)
    except KeyboardInterrupt:
        print_error("已取消")
        return 130

    if result.reused:
        print_success(f"文件已存在, 复用: {result.path}")
    else:
        speed = result.size / result.elapsed if result.elapsed > 0 else 0
        print_success(f"下载完成: {result.path} ({format_size(result.size)}, {format_duration(result.elapsed)}, {format_size(speed)}/s)")

    # ---- 后处理
    if variant == "portable":
        if args.extract:
            out_dir = Path(args.extract_dir).expanduser() if args.extract_dir else dest_dir / Path(filename).stem
            count = extract_archive(result.path, out_dir, progress=not args.no_progress)
            exe = find_executable(out_dir)
            print_success(f"已解压 {count} 个文件到: {out_dir}")
            if exe:
                print_info(f"可执行文件: {exe}")
        return 0

    if args.install:
        if kind not in supported_install_kinds():
            print_error(f"{KIND_LABELS[kind]} 不支持自动安装, 请手动运行: {result.path}")
            return 3
        if not args.yes and not confirm(f"运行 {KIND_LABELS[kind]} 安装到{'指定目录' if args.install_dir else '默认位置'}?", default=True):
            print_warn("已跳过安装")
            return 0
        install_options = InstallOptions(silent=not args.interactive, install_dir=Path(args.install_dir).expanduser() if args.install_dir else None, wait=not args.no_wait)
        outcome = run_installer(result.path, kind, install_options)
        print_success(outcome.message)
    return 0


def variant_label(variant: str) -> str:
    return "安装包" if variant == "installer" else "便携版"


def print_divider_safe(title: str) -> None:
    from hanafubuki.utils.term import print_divider

    print_divider(title=title)


def register_download(subparsers: argparse._SubParsersAction) -> None:
    """注册 download 子命令"""
    parser = subparsers.add_parser("download", help="下载安装包 (默认) 或便携版")
    parser.add_argument("--variant", type=variant_choice, default="installer", metavar="TYPE", help="版本类型: installer (安装包, 默认) / portable (便携版)")
    add_target_arguments(parser, include_kind=True, include_version=True)
    parser.add_argument("--dest", type=Path, default=None, metavar="DIR", help="下载目录 (默认: ~/Downloads/Hanafubuki 或 ~/Downloads/Hanafubuki-Portable)")
    parser.add_argument("--overwrite", action="store_true", help="已存在同名文件时重新下载")
    parser.add_argument("--no-progress", action="store_true", help="不显示进度条")

    portable_group = parser.add_argument_group("便携版")
    portable_group.add_argument("--extract", action="store_true", help="下载后解压便携版")
    portable_group.add_argument("--extract-dir", type=Path, default=None, metavar="DIR", help="解压目录 (默认: <dest>/<文件名去扩展名>)")

    install_group = parser.add_argument_group("安装包")
    install_group.add_argument("--install", action="store_true", help="下载后运行安装程序")
    install_group.add_argument("--install-dir", type=Path, default=None, metavar="DIR", help="安装目录 (NSIS /D=, MSI INSTALLDIR=)")
    install_group.add_argument("--interactive", action="store_true", help="交互式安装 (显示安装向导), 默认静默")
    install_group.add_argument("--no-wait", action="store_true", help="启动安装程序后不等待其退出")
    install_group.add_argument("-y", "--yes", action="store_true", help="跳过安装前的确认")
    parser.set_defaults(func=download_cli)
