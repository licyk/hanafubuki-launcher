"""基于 urllib 的文件下载器

特性:
- HTTP Range 断点续传: 已存在的 `<name>.part` 文件从断点继续
- 已完成的正式文件默认直接复用, `overwrite=True` 时重新下载
- 流式写入 + 进度条, 不把整个文件读入内存
- 可选 SHA-256 校验
- 对连接中断做有限次自动续传重试
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from hanafubuki.downloader.exceptions import (
    ChecksumMismatchError,
    DownloadError,
    DownloadInterruptedError,
    InsufficientSpaceError,
)
from hanafubuki.sources.http import DEFAULT_USER_AGENT, ProxySettings, build_opener, current_opener
from hanafubuki.utils.progress import ProgressBar

CHUNK_SIZE = 64 * 1024
PART_SUFFIX = ".part"
DEFAULT_RESUME_RETRIES = 5
DEFAULT_TIMEOUT = 60.0


@dataclass(frozen=True)
class DownloadOptions:
    """下载选项"""

    dest_dir: Path
    """保存目录"""
    filename: str | None = None
    """保存文件名; None 时从 URL 推断"""
    overwrite: bool = False
    """已存在同名正式文件时是否重新下载"""
    resume: bool = True
    """是否允许从 `.part` 文件续传"""
    progress: bool = True
    """是否显示进度条 (非 TTY 时自动关闭)"""
    expected_size: int | None = None
    """清单中声明的文件大小, 用于预检与进度条"""
    sha256: str | None = None
    """期望的 SHA-256 (十六进制)"""
    timeout: float = DEFAULT_TIMEOUT
    """单次读超时秒数"""
    resume_retries: int = DEFAULT_RESUME_RETRIES
    """连接中断后自动续传的最大次数"""
    min_free_space: int = 0
    """下载前要求的目标磁盘最小剩余字节; 0 表示不检查 (检查时还会加上文件大小)"""
    color: bool | None = None
    """进度条是否着色; None 自动"""


@dataclass(frozen=True)
class DownloadResult:
    """下载结果"""

    path: Path
    size: int
    resumed_from: int
    """续传起始字节; 0 表示从头下载"""
    elapsed: float
    """耗时秒数"""
    reused: bool
    """True 表示复用了已存在的完整文件, 未发生下载"""
    sha256: str
    """下载后计算的 SHA-256 (未计算时为空字符串)"""


def _filename_from_url(url: str) -> str:
    from urllib.parse import parse_qs, unquote, urlparse

    parsed = urlparse(url)
    # ModelScope 把真实路径放在查询参数 FilePath 中
    query = parse_qs(parsed.query)
    for key in ("FilePath", "filepath", "file", "path"):
        if query.get(key):
            candidate = unquote(query[key][0]).replace("\\", "/")
            name = candidate.rsplit("/", 1)[-1]
            if name:
                return name
    name = unquote(parsed.path).rsplit("/", 1)[-1]
    return name or "download.bin"


def _free_space(path: Path) -> int | None:
    try:
        usage = shutil.disk_usage(str(path))
        return usage.free
    except OSError:
        return None


def file_sha256(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """计算文件的 SHA-256 (十六进制)"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _open_range_request(
    url: str,
    start: int,
    timeout: float,
    opener: urllib.request.OpenerDirector,
):
    """发送带 Range 头的 GET 请求并返回响应; 服务器忽略 Range 时返回完整响应"""
    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "*/*"}
    if start > 0:
        headers["Range"] = f"bytes={start}-"
    request = urllib.request.Request(url, headers=headers, method="GET")
    return opener.open(request, timeout=timeout)


def _check_disk_space(dest_dir: Path, need_bytes: int, min_free: int) -> None:
    free = _free_space(dest_dir)
    if free is None:
        return
    required = need_bytes + min_free
    if free < required:
        raise InsufficientSpaceError(f"磁盘空间不足: {dest_dir} 剩余 {free / 1024 / 1024:.1f} MB, 需要 {required / 1024 / 1024:.1f} MB")


def download_file(
    url: str,
    options: DownloadOptions,
    *,
    opener: urllib.request.OpenerDirector | None = None,
) -> DownloadResult:
    """下载文件到指定目录

    Args:
        url: 下载地址
        options: 下载选项
        opener: 自定义 urllib opener (默认使用系统代理)
    Returns:
        DownloadResult: 保存路径、大小、是否续传、耗时、哈希
    Raises:
        ChecksumMismatchError: 哈希校验失败
        DownloadError: HTTP 错误等不可恢复失败
        DownloadInterruptedError: 用户中断
        InsufficientSpaceError: 磁盘空间不足
    """
    started = time.monotonic()
    dest_dir = Path(options.dest_dir).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)

    filename = options.filename or _filename_from_url(url)
    target = dest_dir / filename
    part = dest_dir / f"{filename}{PART_SUFFIX}"
    # 未指定 opener 时复用 sources.http 中安装的全局 opener (已含代理配置)
    director = opener or current_opener() or build_opener(ProxySettings(mode="off", address=""))

    # 1. 已有完整文件
    if target.exists() and target.stat().st_size > 0 and not options.overwrite:
        size = target.stat().st_size
        digest = file_sha256(target) if options.sha256 else ""
        if options.sha256 and digest.lower() != options.sha256.lower():
            raise ChecksumMismatchError(str(target), options.sha256, digest)
        return DownloadResult(
            path=target,
            size=size,
            resumed_from=0,
            elapsed=time.monotonic() - started,
            reused=True,
            sha256=digest,
        )

    if target.exists() and options.overwrite:
        target.unlink()

    # 2. 续传起点
    resume_from = 0
    if options.resume and part.exists():
        resume_from = part.stat().st_size
        if options.expected_size is not None and resume_from >= options.expected_size:
            # .part 已经不小于声明大小: 视为损坏, 重新下载
            part.unlink()
            resume_from = 0
    elif part.exists():
        part.unlink()

    # 3. 磁盘空间预检
    if options.expected_size is not None:
        _check_disk_space(dest_dir, max(options.expected_size - resume_from, 0), options.min_free_space)

    # 4. 下载循环 (带自动续传重试)
    attempt = 0
    while True:
        try:
            _download_once(
                url=url,
                part=part,
                resume_from=resume_from,
                options=options,
                director=director,
            )
            break
        except KeyboardInterrupt:
            raise DownloadInterruptedError(f"下载已中断, 已保存 {part.stat().st_size if part.exists() else 0} 字节到 {part}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            attempt += 1
            current = part.stat().st_size if part.exists() else 0
            if attempt > options.resume_retries:
                raise DownloadError(f"下载失败 (已重试 {attempt - 1} 次): {exc}; 已保存 {current} 字节到 {part}") from exc
            resume_from = current
            time.sleep(min(2.0**attempt, 10.0))
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and part.exists():
                # Range 不满足: .part 比远端文件大, 丢弃后重下
                part.unlink()
                resume_from = 0
                continue
            raise DownloadError(f"HTTP {exc.code}: {exc.reason} ({url})") from exc

    # 5. 大小校验
    final_size = part.stat().st_size
    if options.expected_size is not None and final_size != options.expected_size:
        raise DownloadError(f"下载完成但大小不符: 期望 {options.expected_size} 字节, 实际 {final_size} 字节 ({part}); 可删除 .part 文件后重试")

    # 6. 哈希校验
    digest = ""
    if options.sha256:
        digest = file_sha256(part)
        if digest.lower() != options.sha256.lower():
            raise ChecksumMismatchError(str(part), options.sha256, digest)

    # 7. 原子替换
    os.replace(part, target)
    return DownloadResult(
        path=target,
        size=final_size,
        resumed_from=resume_from,
        elapsed=time.monotonic() - started,
        reused=False,
        sha256=digest,
    )


def _download_once(
    *,
    url: str,
    part: Path,
    resume_from: int,
    options: DownloadOptions,
    director: urllib.request.OpenerDirector,
) -> None:
    """执行一次 HTTP 请求并写入 .part 文件"""
    with _open_range_request(url, resume_from, options.timeout, director) as response:
        status = response.status
        if status not in (200, 206):
            raise DownloadError(f"HTTP {status} ({url})")

        if status == 200 and resume_from > 0:
            # 服务器不支持 Range, 从头写入
            resume_from = 0

        content_length = response.headers.get("Content-Length")
        if status == 206:
            content_range = response.headers.get("Content-Range", "")
            # bytes 1024-2047/133691912
            total = int(content_range.rsplit("/", 1)[-1]) if "/" in content_range else None
        else:
            total = int(content_length) if content_length and content_length.isdigit() else options.expected_size

        mode = "ab" if resume_from > 0 else "wb"
        bar = ProgressBar(
            total=total,
            desc=part.name[: -len(PART_SUFFIX)],
            disable=not options.progress,
            color=options.color,
        )
        bar.n = resume_from
        downloaded = resume_from
        with bar, part.open(mode) as handle:
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                bar.update(len(chunk))
