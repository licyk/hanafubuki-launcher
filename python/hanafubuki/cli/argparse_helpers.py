"""argparse 辅助 (与 sd-webui-all-in-one 的 cli_manager/argparse_helpers.py 一致)"""

from __future__ import annotations

import argparse


def add_subparsers_with_help(parser: argparse.ArgumentParser, *, dest: str) -> argparse._SubParsersAction:
    """添加在未选择子命令时打印当前层帮助的子解析器

    Args:
        parser: 当前层级的参数解析器
        dest: 用于存储所选子命令名称的属性名
    Returns:
        新创建的子解析器 action
    """
    parser.set_defaults(func=lambda _args: parser.print_help())
    return parser.add_subparsers(dest=dest, required=False)
