"""Download helpers for media returned by the aggregation API."""

from __future__ import annotations

import mimetypes
import os
import re
import hashlib
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests


def safe_path_component(value: object, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value or "").strip())
    name = name.rstrip(". ")[:80]
    return name or fallback


def work_directory(download_root: str, media: dict) -> str:
    platform = safe_path_component(media.get("platform"), "未知平台")
    title = safe_path_component(media.get("title"), "未命名作品")
    raw_media_id = str(media.get("media_id") or "").strip()
    if raw_media_id:
        media_id = safe_path_component(raw_media_id, "无ID")
    else:
        identity_source = str(media.get("video_url") or "|".join(media.get("image_urls", [])))
        digest = hashlib.sha256(identity_source.encode("utf-8")).hexdigest()[:10]
        media_id = f"无ID_{digest}"
    return os.path.join(download_root, f"{platform}_{title}_{media_id}")


def extension_for_response(url: str, content_type: str, fallback: str) -> str:
    media_type = content_type.split(";", 1)[0].strip().lower()
    guessed = mimetypes.guess_extension(media_type) if media_type else None
    if guessed == ".jpe":
        guessed = ".jpg"
    if guessed:
        return guessed
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) else fallback


class AggregatedMediaDownloader:
    """Save an aggregation result into one isolated work directory."""

    def __init__(self, user_agent: str) -> None:
        self.headers = {"User-Agent": user_agent}

    def download(
        self,
        media: dict,
        download_root: str,
        progress_callback: Callable[[int, int, str], None] | None = None,
        file_progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> tuple[str, list[str], list[str]]:
        destination = work_directory(download_root, media)
        os.makedirs(destination, exist_ok=True)
        files: list[str] = []
        errors: list[str] = []
        sources: list[tuple[str, str, str]] = []
        if media.get("video_url"):
            sources.append((str(media["video_url"]), "video", "video"))
        for index, image_url in enumerate(media.get("image_urls", []), start=1):
            sources.append((str(image_url), f"{index:03d}", "image"))

        total = len(sources)
        for index, (url, stem, kind) in enumerate(sources, start=1):
            try:
                saved_path = self._download_one(
                    url, destination, stem, ".mp4" if kind == "video" else ".jpg",
                    lambda downloaded, total: file_progress_callback(stem, downloaded, total)
                    if file_progress_callback else None,
                )
                files.append(saved_path)
                if progress_callback:
                    progress_callback(index, total, f"已保存 {os.path.basename(saved_path)}")
            except Exception as error:
                errors.append(f"{stem}: {error}")
                if progress_callback:
                    progress_callback(index, total, f"{stem} 下载失败")
        return destination, files, errors

    def _download_one(
        self, url: str, directory: str, stem: str, fallback_extension: str,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> str:
        response = requests.get(url, headers=self.headers, stream=True, timeout=30)
        response.raise_for_status()
        extension = extension_for_response(
            url, response.headers.get("content-type", ""), fallback_extension
        )
        output = os.path.join(directory, f"{stem}{extension}")
        temporary = f"{output}.part"
        try:
            try:
                total_bytes = int(response.headers.get("content-length", "0"))
            except (TypeError, ValueError):
                total_bytes = 0
            downloaded_bytes = 0
            if progress_callback:
                progress_callback(downloaded_bytes, total_bytes)
            with open(temporary, "wb") as file:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        file.write(chunk)
                        downloaded_bytes += len(chunk)
                        if progress_callback:
                            progress_callback(downloaded_bytes, total_bytes)
            os.replace(temporary, output)
            return output
        except Exception:
            if os.path.exists(temporary):
                os.remove(temporary)
            raise
