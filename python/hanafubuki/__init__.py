"""Hanafubuki 下载器

仅依赖 Python 标准库实现的 Hanafubuki 桌面版 / 便携版下载与管理工具。
"""

from hanafubuki.version import VERSION

# The name most tools look for; `VERSION` is what the release workflow's version file holds.
__version__ = VERSION

__all__ = ["VERSION", "__version__"]
