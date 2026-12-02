"""安装包执行：Windows NSIS / MSI, Linux AppImage / deb / rpm, macOS dmg

- Windows NSIS: `setup.exe /S /D=<dir>` (Tauri NSIS 静默); 不静默时为官方 passive 模式
- Windows MSI: `msiexec /i <file> /qn INSTALLDIR=<dir>` 或交互式
- Linux AppImage: 赋予可执行位并放置到位 (不需要安装程序)
- Linux deb/rpm: `pkexec` + 系统包管理器 (需要图形授权)
- macOS dmg: `hdiutil attach` 挂载
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from hanafubuki.core.models import ArtifactKind
from hanafubuki.installer.exceptions import InstallerFailedError, UnsupportedArchiveError


@dataclass(frozen=True)
class InstallOptions:
    """安装选项"""

    silent: bool = True
    """是否静默安装 (无 GUI 交互)"""
    install_dir: Path | None = None
    """安装目录; None 使用安装程序默认位置"""
    wait: bool = True
    """是否等待安装程序退出"""
    timeout: float = 1800.0
    """等待安装程序的超时秒数"""


@dataclass(frozen=True)
class InstallResult:
    """安装结果"""

    returncode: int
    command: tuple[str, ...]
    launched: bool
    """False 表示只是把文件放置到位 (例如 AppImage), 没有运行安装程序"""
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def supported_install_kinds() -> tuple[ArtifactKind, ...]:
    """返回可以由本工具执行安装的制品类型"""
    return ("nsis", "msi", "appimage", "deb", "rpm", "dmg")


def _linux_package_command(kind: ArtifactKind, installer: Path) -> tuple[str, ...]:
    """按发行版选择包管理器命令"""
    installer_path = str(installer)
    if kind == "deb":
        candidates = (
            ("apt-get", ("install", "-y", installer_path)),
            ("apt", ("install", "-y", installer_path)),
        )
    else:
        candidates = (
            ("dnf", ("install", "-y", installer_path)),
            ("yum", ("install", "-y", installer_path)),
            ("zypper", ("install", "-y", installer_path)),
        )
    for manager, args in candidates:
        if shutil.which(manager):
            return ("pkexec", manager, *args)
    raise UnsupportedArchiveError(f"未找到可安装 {kind} 包的系统包管理器")


def _build_command(kind: ArtifactKind, installer: Path, options: InstallOptions) -> tuple[tuple[str, ...], str]:
    """构造安装命令; 返回 (命令 argv, 说明)"""
    system = sys.platform
    if kind in ("nsis", "msi"):
        if not system.startswith("win"):
            raise UnsupportedArchiveError("NSIS / MSI 安装包只能在 Windows 上运行")
        if kind == "nsis":
            argv = [str(installer)]
            if options.silent:
                argv.append("/S")
            if options.install_dir is not None:
                # NSIS 的 /D= 必须是最后一个参数 (NSIS 自行解析, 不能加引号)
                argv.append(f"/D={Path(options.install_dir)}")
            return tuple(argv), "NSIS 安装程序"
        argv = ["msiexec", "/i", str(installer)]
        if options.silent:
            argv.append("/qn")
        if options.install_dir is not None:
            argv.append(f"INSTALLDIR={Path(options.install_dir)}")
        if options.silent:
            argv.append("/norestart")
        return tuple(argv), "Windows Installer"

    if kind == "appimage":
        if not system.startswith("linux"):
            raise UnsupportedArchiveError("AppImage 只能在 Linux 上运行")
        return (str(installer),), "AppImage"

    if kind in ("deb", "rpm"):
        if not system.startswith("linux"):
            raise UnsupportedArchiveError("deb / rpm 软件包只能在 Linux 上安装")
        return _linux_package_command(kind, installer), "系统包管理器"

    if kind == "dmg":
        if system != "darwin":
            raise UnsupportedArchiveError("DMG 只能在 macOS 上挂载")
        return ("hdiutil", "attach", "-nobrowse", "-readonly", str(installer)), "磁盘映像挂载"

    raise UnsupportedArchiveError(f"不支持安装的制品类型: {kind}")


def run_installer(installer: Path, kind: ArtifactKind, options: InstallOptions | None = None) -> InstallResult:
    """运行安装程序

    Args:
        installer: 安装包路径
        kind: 制品类型
        options: 安装选项
    Returns:
        InstallResult: 退出码与命令
    Raises:
        UnsupportedArchiveError: 当前平台无法安装该类型
        InstallerFailedError: 安装程序返回非零退出码 (仅 wait=True 时)
    """
    opts = options or InstallOptions()
    installer = Path(installer)
    if not installer.is_file():
        raise InstallerFailedError(f"安装包不存在: {installer}", returncode=-1)

    if kind == "appimage":
        if opts.install_dir is not None:
            opts.install_dir.mkdir(parents=True, exist_ok=True)
            target = opts.install_dir / installer.name
            shutil.copy2(installer, target)
            installer = target
        installer.chmod(installer.stat().st_mode | 0o755)
        return InstallResult(returncode=0, command=(), launched=False, message=f"已放置 AppImage: {installer}")

    argv, description = _build_command(kind, installer, opts)
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL if opts.silent else None,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise InstallerFailedError(f"无法启动{description}: {exc}", returncode=-1) from exc

    if not opts.wait:
        return InstallResult(returncode=0, command=argv, launched=True, message=f"{description}已启动 (后台运行)")

    try:
        returncode = process.wait(timeout=opts.timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        raise InstallerFailedError(f"{description}超时 ({opts.timeout:.0f}s)", returncode=-1) from None

    if returncode != 0:
        raise InstallerFailedError(f"{description}失败, 退出码 {returncode}", returncode=returncode)
    return InstallResult(returncode=0, command=argv, launched=True, message=f"{description}完成")
