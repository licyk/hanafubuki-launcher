"""Hanafubuki 下载器命令行入口

子命令注册方式参考 sd-webui-all-in-one: 每个模块提供 `register_xxx(subparsers)`,
在根解析器上挂载, 未选择子命令时打印当前层级帮助。
"""

from __future__ import annotations

import argparse
import sys

from hanafubuki import __version__
from hanafubuki.cli.argparse_helpers import add_subparsers_with_help
from hanafubuki.cli.download import register_download
from hanafubuki.cli.helpers import proxy_choice, source_choice
from hanafubuki.cli.query import register_query
from hanafubuki.downloader.exceptions import DownloadError
from hanafubuki.installer.exceptions import InstallError
from hanafubuki.network import ProxyArgumentError, resolve_proxy_settings
from hanafubuki.sources import DEFAULT_SOURCE, configure_network
from hanafubuki.sources.exceptions import (
    ArtifactUnavailableError,
    HttpError,
    ManifestError,
    ManifestUnavailableError,
)
from hanafubuki.utils.term import print_error, print_info, set_color_enabled

APP_NAME = "hanafubuki"
DESCRIPTION = "Hanafubuki 桌面版 / 便携版下载与管理工具"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_FAILURE = 1
EXIT_UNAVAILABLE = 3


def build_parser() -> argparse.ArgumentParser:
    """构建根解析器"""
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  hanafubuki download                               # 当前平台推荐的安装包 (最新版)\n"
            "  hanafubuki download --variant portable            # 当前平台便携版\n"
            "  hanafubuki download --variant portable --extract  # 便携版下载后解压到目标目录\n"
            "  hanafubuki download --version 0.4.20 --kind msi   # 指定版本与制品类型\n"
            "  hanafubuki download --platform linux --arch aarch64 --dest ./out\n"
            "  hanafubuki list                                   # 列出全部版本\n"
            "  hanafubuki list --platform windows --kind nsis     # 按平台/类型过滤\n"
            "  hanafubuki info                                   # 当前平台的最新版详情\n"
            "  hanafubuki --source hf list                       # 使用 Hugging Face 数据源\n"
            "  hanafubuki --proxy http://127.0.0.1:7890 list     # 指定代理\n"
            "  hanafubuki --no-proxy list                        # 禁用代理直连\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}", help="显示版本号")
    parser.add_argument("--no-color", action="store_true", help="禁用彩色输出")
    parser.add_argument(
        "--source",
        type=source_choice,
        default=DEFAULT_SOURCE,
        metavar="NAME",
        help="数据源: auto (默认, ModelScope 优先, 失败自动回退 Hugging Face) / modelscope / huggingface (只用该源); 别名 ms / hf",
    )
    parser.add_argument("--timeout", type=float, default=30.0, metavar="SEC", help="HTTP 请求超时秒数 (默认: 30)")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出 (适用于查询类命令)")
    parser.add_argument("--debug", action="store_true", help="显示错误堆栈")
    proxy_group = parser.add_mutually_exclusive_group()
    proxy_group.add_argument(
        "--proxy",
        type=proxy_choice,
        default="auto",
        metavar="auto|URL",
        help="代理设置: auto (默认, 检测系统代理并测试连通性) 或代理地址如 http://127.0.0.1:7890 (支持 http/socks)",
    )
    proxy_group.add_argument("--no-proxy", action="store_true", help="禁用代理, 使用直连 (显式忽略系统与环境代理)")

    subparsers = add_subparsers_with_help(parser, dest="command")
    register_download(subparsers)
    register_query(subparsers)
    return parser


def _apply_color_flags(args: argparse.Namespace) -> None:
    if args.no_color:
        set_color_enabled(False)
    elif args.json:
        # JSON 输出不应夹杂 ANSI 颜色
        set_color_enabled(False)


def _configure_network(args: argparse.Namespace) -> int | None:
    """根据参数配置代理与 opener

    Returns:
        出错时返回退出码, 否则返回 None
    """
    if args.no_proxy:
        mode = "off"
    else:
        mode = args.proxy
    try:
        settings = resolve_proxy_settings(mode)
    except ProxyArgumentError as exc:
        print_error(f"代理参数无效: {exc}")
        return EXIT_USAGE
    configure_network(settings)
    if not args.json and not args.no_color:
        print_info(settings.notes, prefix="NET")
    return None


def _exit_with_error(args: argparse.Namespace, exc: BaseException) -> int:
    """把异常转换为退出码并打印"""
    if getattr(args, "debug", False):
        import traceback

        traceback.print_exc()
    if isinstance(exc, ManifestUnavailableError):
        print_error(str(exc))
        for line in exc.describe_attempts().splitlines():
            print_error(line, prefix="    ")
        return EXIT_UNAVAILABLE
    if isinstance(exc, (ArtifactUnavailableError, HttpError, ManifestError)):
        print_error(str(exc))
        return EXIT_UNAVAILABLE
    if isinstance(exc, DownloadError):
        print_error(f"下载失败: {exc}")
        return EXIT_FAILURE
    if isinstance(exc, InstallError):
        print_error(f"安装失败: {exc}")
        return EXIT_FAILURE
    if isinstance(exc, KeyboardInterrupt):
        print_error("已取消")
        return 130
    print_error(f"{type(exc).__name__}: {exc}")
    return EXIT_FAILURE


def main(argv: list[str] | None = None) -> int:
    """命令行入口

    Returns:
        进程退出码: 0 成功, 1 失败, 2 参数错误, 3 数据源不可用/目标不存在, 130 用户中断
    """
    parser = build_parser()
    try:
        # argparse 的参数错误与 --version/--help 会直接 SystemExit, 这里统一转成返回值,
        # 使 main() 作为库函数调用时行为一致
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else EXIT_OK

    _apply_color_flags(args)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return EXIT_OK
    code = _configure_network(args)
    if code is not None:
        return code
    try:
        result = func(args)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else EXIT_OK
    except argparse.ArgumentTypeError as exc:
        print_error(str(exc))
        return EXIT_USAGE
    except Exception as exc:
        return _exit_with_error(args, exc)
    return EXIT_OK if result is None else int(result)


def entry_point() -> None:
    """console_scripts 入口点 (pyproject.toml 中的 `hanafubuki`)"""
    sys.exit(main())


__all__ = ["APP_NAME", "build_parser", "entry_point", "main"]
