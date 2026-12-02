"""压缩包解压 (仅标准库: zipfile / tarfile)

安全: 拒绝绝对路径与 `..` 路径穿越 (zip slip), 拒绝指向归档外部的链接。
"""

from __future__ import annotations

import os
import shutil
import tarfile
import zipfile
from pathlib import Path
from typing import Literal

from hanafubuki.installer.exceptions import ExtractError, UnsupportedArchiveError
from hanafubuki.utils.progress import ProgressBar

ArchiveFormat = Literal["zip", "tar-gz", "tar-xz", "tar-bz2", "tar"]
TarMode = Literal["r:gz", "r:xz", "r:bz2", "r:"]
"""tarfile.open 的读取模式 (与 ArchiveFormat 一一对应)"""

_TAR_MODES: dict[str, TarMode] = {
    "tar-gz": "r:gz",
    "tar-xz": "r:xz",
    "tar-bz2": "r:bz2",
    "tar": "r:",
}


def detect_archive_format(path: Path) -> ArchiveFormat:
    """根据文件名判断压缩包格式

    Raises:
        UnsupportedArchiveError: 扩展名未知
    """
    name = path.name.lower()
    if name.endswith(".zip"):
        return "zip"
    if name.endswith((".tar.gz", ".tgz")):
        return "tar-gz"
    if name.endswith(".tar.xz"):
        return "tar-xz"
    if name.endswith(".tar.bz2"):
        return "tar-bz2"
    if name.endswith(".tar"):
        return "tar"
    raise UnsupportedArchiveError(f"不支持的压缩包格式: {path.name}")


def _safe_target(root: Path, name: str) -> Path | None:
    """把归档内的成员名映射到 root 下的安全路径; 非法时返回 None"""
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) > 1 and normalized[1] == ":"):
        return None
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    if not parts:
        return None
    return root.joinpath(*parts)


def _link_stays_inside(archive_dir: str, link_name: str, root: Path) -> bool:
    """判断归档内相对链接解析后是否仍停留在 root 内"""
    joined = os.path.normpath(os.path.join(archive_dir, link_name))
    return _safe_target(root, joined) is not None and not joined.startswith("..")


def _unzip(source: Path, dest: Path, *, progress: bool) -> int:
    extracted = 0
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        total_bytes = sum(info.file_size for info in infos)
        bar = ProgressBar(total=total_bytes or None, desc="解压", disable=not progress)
        with bar:
            for info in infos:
                target = _safe_target(dest, info.filename)
                if target is None:
                    raise ExtractError(f"压缩包包含非法路径: {info.filename!r}")
                unix_mode = (info.external_attr >> 16) & 0o7777
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    link_to = archive.read(info).decode("utf-8", errors="replace")
                    if not _link_stays_inside(os.path.dirname(info.filename), link_to, dest):
                        raise ExtractError(f"压缩包包含指向外部的符号链接: {info.filename!r}")
                    continue
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                extracted += 1
                bar.update(info.file_size)
                if unix_mode and os.name != "nt":
                    os.chmod(target, unix_mode)
    return extracted


def _untar(source: Path, dest: Path, *, mode: TarMode, progress: bool) -> int:
    extracted = 0
    with tarfile.open(source, mode) as archive:
        members = archive.getmembers()
        total_bytes = sum(member.size for member in members if member.isfile())
        bar = ProgressBar(total=total_bytes or None, desc="解压", disable=not progress)
        with bar:
            for member in members:
                target = _safe_target(dest, member.name)
                if target is None:
                    raise ExtractError(f"压缩包包含非法路径: {member.name!r}")
                if member.issym() or member.islnk():
                    if not _link_stays_inside(os.path.dirname(member.name), member.linkname, dest):
                        raise ExtractError(f"压缩包包含指向外部的链接: {member.name!r} -> {member.linkname!r}")
                    continue
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                src = archive.extractfile(member)
                if src is None:
                    continue
                with src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                extracted += 1
                bar.update(member.size)
                if os.name != "nt":
                    os.chmod(target, member.mode & 0o7777)
    return extracted


def extract_archive(
    archive_path: Path,
    dest_dir: Path,
    *,
    progress: bool = True,
    overwrite: bool = True,
    strip_components: int = 0,
) -> int:
    """解压压缩包到目标目录

    Args:
        archive_path: 压缩包路径
        dest_dir: 目标目录 (不存在时创建)
        progress: 是否显示进度条
        overwrite: 目标文件已存在时是否覆盖
        strip_components: 去掉路径开头的 N 层目录 (tar.gz 内有单一顶层目录时常用)
    Returns:
        解压的文件数
    Raises:
        UnsupportedArchiveError: 格式未知
        ExtractError: 路径非法或 IO 失败
    """
    archive_path = Path(archive_path)
    dest_dir = Path(dest_dir).expanduser()
    if not archive_path.is_file():
        raise ExtractError(f"压缩包不存在: {archive_path}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    fmt = detect_archive_format(archive_path)

    if strip_components > 0:
        temp_dir = dest_dir / f".{archive_path.stem}.strip-tmp"
        try:
            count = _extract_to(archive_path, temp_dir, fmt, progress)
            _apply_strip(temp_dir, dest_dir, strip_components, overwrite)
            return count
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return _extract_to(archive_path, dest_dir, fmt, progress)


def _extract_to(source: Path, dest: Path, fmt: ArchiveFormat, progress: bool) -> int:
    try:
        if fmt == "zip":
            return _unzip(source, dest, progress=progress)
        return _untar(source, dest, mode=_TAR_MODES[fmt], progress=progress)
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as exc:
        raise ExtractError(f"解压失败: {exc}") from exc


def _apply_strip(src_root: Path, dest: Path, components: int, overwrite: bool) -> None:
    """把 src_root 下去掉前 components 层目录后的内容移动到 dest"""
    for src in src_root.rglob("*"):
        if not src.is_file():
            continue
        relative = src.relative_to(src_root)
        if len(relative.parts) <= components:
            continue
        target = dest.joinpath(*relative.parts[components:])
        if target.exists() and not overwrite:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target))


def find_executable(
    directory: Path,
    *,
    names: tuple[str, ...] = ("hanafubuki-launcher.exe", "hanafubuki-launcher", "hanafubuki.exe", "hanafubuki"),
) -> Path | None:
    """在目录 (含一级子目录) 中查找主可执行文件"""
    for name in names:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    if directory.is_dir():
        for child in sorted(directory.iterdir()):
            if child.is_dir():
                for name in names:
                    candidate = child / name
                    if candidate.is_file():
                        return candidate
    return None
