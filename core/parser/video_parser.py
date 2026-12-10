"""Video parser module for extracting Douyin video information."""

from __future__ import annotations

import os
import json
import re
import time
from typing import Callable, Optional

import requests


class VideoParser:
    """Parses Douyin video data and extracts metadata."""

    def __init__(self, cookie: str = "") -> None:
        self.cookie = cookie
        self.user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/130.0.0.0 Safari/537.36"
        )

    @staticmethod
    def get_content_type(data: dict) -> str:
        aweme = data.get("aweme_detail") or {}
        aweme_type = aweme.get("aweme_type", 0)

        if aweme_type in (0, 4):
            return "video"
        elif aweme_type in (2, 68):
            return "image"
        elif aweme.get("images"):
            return "image"
        return "video"

    @staticmethod
    def extract_image_data(data: dict) -> Optional[dict]:
        aweme = data.get("aweme_detail") or {}
        images = aweme.get("images") or []

        if not images:
            return None

        live_urls_set: set[str] = set()
        static_urls_set: set[str] = set()
        watermark_urls_set: set[str] = set()

        for img in images:
            if not isinstance(img, dict):
                continue

            live_photo_type = img.get("live_photo_type", 0)
            clip_type = img.get("clip_type", 0)
            has_video = bool(img.get("video"))

            is_animated_flag = (
                live_photo_type == 1
                or clip_type == 5
                or has_video
                or img.get("is_animated") in (True, 1)
                or img.get("animated") in (True, 1)
                or img.get("image_type") == "animated"
                or img.get("type") == "animated"
                or img.get("format") == "gif"
                or str(img.get("image_type", "")).lower() == "live"
            )

            if has_video and is_animated_flag:
                video_obj = img.get("video", {})
                play_addr = video_obj.get("play_addr", {})
                play_url_list = play_addr.get("url_list", [])
                if play_url_list:
                    url = play_url_list[0]
                    if url and isinstance(url, str):
                        clean_url = url.split("&watermark=")[0].split("&logo_name=")[0]
                        live_urls_set.add(clean_url)
                        continue

                download_addr = video_obj.get("download_addr", {})
                download_url_list = download_addr.get("url_list", [])
                if download_url_list:
                    url = download_url_list[0]
                    if url and isinstance(url, str):
                        clean_url = url.split("&watermark=")[0].split("&logo_name=")[0]
                        live_urls_set.add(clean_url)
                        continue

            if not (has_video and is_animated_flag):
                url_list = img.get("url_list") or []
                if url_list:
                    url = url_list[0]
                    if url and isinstance(url, str):
                        url_lower = url.lower()
                        is_live_indicator = (
                            is_animated_flag
                            or any(
                                indicator in url_lower
                                for indicator in [".gif", "gif", "animated", "motion", "live"]
                            )
                            or "format=gif" in url_lower
                            or "animated=1" in url_lower
                            or "motion=1" in url_lower
                            or "type=animated" in url_lower
                            or "is_animated=1" in url_lower
                        )
                        if is_live_indicator:
                            live_urls_set.add(url)
                        else:
                            static_urls_set.add(url)

            if not (has_video and is_animated_flag):
                download_list = img.get("download_url_list") or []
                if download_list:
                    url = download_list[0]
                    if url and isinstance(url, str):
                        watermark_urls_set.add(url)

        live_urls = list(live_urls_set)
        static_urls = list(static_urls_set)
        watermark_urls = list(watermark_urls_set)

        if live_urls:
            final_urls = live_urls
            is_live = True
        elif static_urls:
            final_urls = static_urls
            is_live = False
        elif watermark_urls:
            final_urls = watermark_urls
            is_live = False
        else:
            return None

        seen_clean: set[str] = set()
        deduplicated_urls: list[str] = []
        for url in final_urls:
            clean_url = url.split("?")[0] if "?" in url else url
            if clean_url not in seen_clean:
                seen_clean.add(clean_url)
                deduplicated_urls.append(url)

        if not deduplicated_urls:
            return None

        return {
            "image_urls": deduplicated_urls,
            "image_urls_watermark": watermark_urls,
            "image_count": len(deduplicated_urls),
            "preview_url": deduplicated_urls[0] if deduplicated_urls else None,
            "is_live": is_live,
        }

    @staticmethod
    def extract_nwm_url(data: dict) -> Optional[str]:
        qualities = VideoParser.extract_video_qualities(data)
        if not qualities:
            return None
        return qualities[0]["url"]

    @staticmethod
    def extract_video_qualities(data: dict) -> list[dict]:
        aweme = data.get("aweme_detail") or {}
        video = aweme.get("video") or {}
        bit_rate_list: list[object] = []
        for field in ("bit_rate", "bitRate", "bitRateList"):
            value = video.get(field)
            if isinstance(value, list) and value:
                bit_rate_list = value
                break

        qualities: list[dict] = []

        if bit_rate_list:
            for bit_rate_info in bit_rate_list:
                if not isinstance(bit_rate_info, dict):
                    continue

                play_addr_br = bit_rate_info.get("play_addr") or {}
                if not isinstance(play_addr_br, dict):
                    play_addr_br = {}
                url_list_br = play_addr_br.get("url_list") or []
                if not url_list_br:
                    play_addr_list = bit_rate_info.get("playAddr") or []
                    if isinstance(play_addr_list, list):
                        url_list_br = [
                            item["src"]
                            for item in play_addr_list
                            if isinstance(item, dict) and isinstance(item.get("src"), str)
                        ]
                bit_rate = bit_rate_info.get("bit_rate", bit_rate_info.get("bitRate", 0))
                gear_name = bit_rate_info.get("gear_name", bit_rate_info.get("gearName", ""))

                ratio = VideoParser._extract_quality_ratio(
                    bit_rate_info, play_addr_br, gear_name
                )
                resolution = VideoParser._extract_resolution(
                    play_addr_br, bit_rate_info
                )

                candidates = VideoParser._prioritize_video_urls(url_list_br)
                if candidates:
                    display_resolution = resolution or ratio
                    quality_label = (
                        f"{display_resolution} ({bit_rate // 1000}Kbps)"
                        if bit_rate
                        else display_resolution
                    )
                    if gear_name == "verified_original":
                        quality_label = f"{quality_label} · 原画探测"
                    qualities.append(
                        {
                            "url": candidates[0],
                            "backup_urls": candidates[1:],
                            "ratio": ratio,
                            "resolution": resolution,
                            "bit_rate": bit_rate,
                            "quality_label": quality_label,
                            "gear_name": gear_name,
                        }
                    )

        # ``bit_rate`` can include MP4 and DASH variants of one resolution.
        # Keep the highest bitrate option per resolution while preserving the
        # requested global bitrate order for the recommended first option.
        best_by_ratio: dict[str, dict] = {}
        for quality in qualities:
            # Some providers put a long-side value in ``gear_name`` (for
            # example ``1920p`` for a 1080×1920 portrait video).  Actual
            # source pixels are the reliable definition of one resolution.
            resolution_key = quality["resolution"] or quality["ratio"]
            existing = best_by_ratio.get(resolution_key)
            if existing is None or quality["bit_rate"] > existing["bit_rate"]:
                best_by_ratio[resolution_key] = quality

        if best_by_ratio:
            return sorted(
                best_by_ratio.values(),
                key=lambda quality: int(quality.get("bit_rate") or 0),
                reverse=True,
            )

        fallback_urls = VideoParser._fallback_video_urls(video)
        if not fallback_urls:
            return []

        resolution = VideoParser._extract_resolution(video, video)
        ratio = VideoParser._extract_quality_ratio({}, video)
        return [{
            "url": fallback_urls[0],
            "backup_urls": fallback_urls[1:],
            "ratio": ratio,
            "resolution": resolution,
            "bit_rate": 0,
            "quality_label": f"{resolution or ratio}（推荐地址）",
            "gear_name": "fallback",
        }]

    @staticmethod
    def _extract_resolution(address: dict, bit_rate_info: dict) -> str:
        """Return the source pixel dimensions for one bitrate option."""
        for source in (address, bit_rate_info):
            width = source.get("width")
            height = source.get("height")
            if (
                isinstance(width, int)
                and isinstance(height, int)
                and width > 0
                and height > 0
            ):
                return f"{width}×{height}"
        return ""

    @staticmethod
    def _prioritize_video_urls(urls: list[object]) -> list[str]:
        """Normalize and rank CDN URLs within one quality tier.

        URLs in a single ``url_list`` are CDN mirrors of the same bitrate, not
        separate quality options.  Prefer a v3-web mirror when supplied, then
        retain every remaining URL as a download fallback without changing its
        host or signature.
        """
        normalized_urls: list[str] = []
        seen_urls: set[str] = set()
        for url in urls:
            if not isinstance(url, str) or not url:
                continue
            normalized_url = url.replace("playwm", "play")
            if normalized_url not in seen_urls:
                seen_urls.add(normalized_url)
                normalized_urls.append(normalized_url)

        v3_urls = [url for url in normalized_urls if "v3-web" in url]
        v26_urls = [
            re.sub(r"://[^/]+", "://v26-luna.douyinvod.com", url, count=1)
            for url in normalized_urls
            if "v26-web" in url
        ]
        other_urls = [
            url for url in normalized_urls
            if "v3-web" not in url and "v26-web" not in url
        ]

        ranked_urls: list[str] = []
        for url in v3_urls + v26_urls + other_urls:
            if url not in ranked_urls:
                ranked_urls.append(url)
        return ranked_urls

    @staticmethod
    def _fallback_video_urls(video: dict) -> list[str]:
        """Return old-format playback URLs only when bitrate tiers are unavailable."""
        raw_urls: list[object] = []
        play_api = video.get("playApi") or video.get("play_api")
        if isinstance(play_api, str):
            raw_urls.append(play_api)

        play_addr = video.get("play_addr") or {}
        if isinstance(play_addr, dict):
            url_list = play_addr.get("url_list") or []
            if isinstance(url_list, list):
                raw_urls.extend(url_list)

        uri = video.get("uri")
        if isinstance(uri, str) and uri:
            raw_urls.append(
                f"https://aweme.snssdk.com/aweme/v1/play/?video_id={uri}&ratio=720p&line=0"
            )
        return VideoParser._prioritize_video_urls(raw_urls)

    @staticmethod
    def _extract_quality_ratio(
        bit_rate_info: dict, address: dict, gear_name: str = ""
    ) -> str:
        """Read a quality label from detail metadata without inferring from bitrate."""
        quality_type = bit_rate_info.get(
            "quality_type", bit_rate_info.get("qualityType")
        )
        if isinstance(quality_type, dict):
            name = quality_type.get("name")
            if isinstance(name, str):
                match = re.search(r"(\d{3,4}p)", name.lower())
                if match:
                    return match.group(1)

        metadata_texts = [gear_name, address.get("url_key", "")]
        video_extra = bit_rate_info.get("video_extra")
        if isinstance(video_extra, str):
            try:
                definition = json.loads(video_extra).get("definition", "")
                if isinstance(definition, str):
                    metadata_texts.append(definition)
            except json.JSONDecodeError:
                pass

        for text in metadata_texts:
            if not isinstance(text, str):
                continue
            match = re.search(r"(?:^|_)(\d{3,4})(?:p|_)(?:\d|$)?", text.lower())
            if not match:
                match = re.search(r"(\d{3,4})p", text.lower())
            if match:
                return f"{match.group(1)}p"

        width = address.get("width")
        height = address.get("height")
        if isinstance(width, int) and isinstance(height, int) and width and height:
            short_side = min(width, height)
            standard_definitions = {360, 480, 540, 720, 864, 960, 1080, 1440, 2160}
            if short_side in standard_definitions:
                return f"{short_side}p"

        return "unknown"

    @staticmethod
    def extract_video_meta(data: dict) -> dict:
        aweme = data.get("aweme_detail") or {}
        author = aweme.get("author") or {}
        video = aweme.get("video") or {}
        cover = video.get("cover") or {}
        cover_list = cover.get("url_list") or []

        content_type = "video"
        if aweme.get("images"):
            content_type = "image"
        elif aweme.get("aweme_type", 0) in (2, 68):
            content_type = "image"

        return {
            "aweme_id": aweme.get("aweme_id"),
            "desc": aweme.get("desc", ""),
            "create_time": aweme.get("create_time"),
            "author": {
                "uid": author.get("uid"),
                "nickname": author.get("nickname"),
                "unique_id": author.get("unique_id"),
                "sec_uid": author.get("sec_uid"),
                "avatar": (
                    author.get("avatar_thumb", {}).get("url_list", [""])[0]
                    if author.get("avatar_thumb")
                    else ""
                ),
            },
            "statistics": {
                "digg_count": aweme.get("statistics", {}).get("digg_count", 0),
                "comment_count": aweme.get("statistics", {}).get("comment_count", 0),
                "share_count": aweme.get("statistics", {}).get("share_count", 0),
                "play_count": aweme.get("statistics", {}).get("play_count", 0),
                "collect_count": aweme.get("statistics", {}).get("collect_count", 0),
            },
            "cover": cover_list[0] if cover_list else "",
            "content_type": content_type,
            "duration": video.get("duration", 0),
            "ratio": video.get("ratio", ""),
        }

    def download_video(
        self,
        url: str,
        save_dir: str,
        filename: Optional[str] = None,
        quality_index: int = 0,
        backup_urls: Optional[list[str]] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> str:
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)

        if filename is None:
            filename = f"video_{int(time.time())}.mp4"

        save_path = os.path.join(save_dir, filename)

        headers = {
            "User-Agent": self.user_agent,
            "Referer": "https://www.douyin.com/",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie

        candidate_urls = [url, *(backup_urls or [])]
        last_error: Optional[Exception] = None
        temp_path = f"{save_path}.part"

        for candidate_url in candidate_urls:
            try:
                response = requests.get(
                    candidate_url, headers=headers, stream=True, timeout=30
                )
                response.raise_for_status()
                try:
                    total_size = int(
                        getattr(response, "headers", {}).get("content-length", 0)
                    )
                except (TypeError, ValueError):
                    total_size = 0
                downloaded_size = 0
                if progress_callback:
                    progress_callback(downloaded_size, total_size)

                with open(temp_path, "wb") as file:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            file.write(chunk)
                            downloaded_size += len(chunk)
                            if progress_callback:
                                progress_callback(downloaded_size, total_size)

                os.replace(temp_path, save_path)
                return save_path
            except Exception as error:
                last_error = error
                if os.path.exists(temp_path):
                    os.remove(temp_path)

        if last_error is not None:
            raise last_error
        raise ValueError("没有可用的视频下载地址")

    def download_images(
        self, image_urls: list[str], save_dir: str, is_live: bool = False
    ) -> list[str]:
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)

        headers = {
            "User-Agent": self.user_agent,
            "Referer": "https://www.douyin.com/",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie

        saved_files: list[str] = []
        for idx, url in enumerate(image_urls, 1):
            ext = ".mp4" if is_live else ".jpg"
            filename = f"{idx:03d}{ext}"
            save_path = os.path.join(save_dir, filename)

            try:
                response = requests.get(url, headers=headers, timeout=30)
                response.raise_for_status()

                with open(save_path, "wb") as f:
                    f.write(response.content)

                saved_files.append(save_path)
            except Exception as e:
                print(f"Failed to download image {idx}: {e}")

        return saved_files
