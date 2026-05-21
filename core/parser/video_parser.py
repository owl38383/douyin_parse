"""Video parser module for extracting Douyin video information."""

from __future__ import annotations

import os
import re
import time
from typing import Optional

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
        play_addr = video.get("play_addr") or {}
        bit_rate_list = video.get("bit_rate") or []
        uri = play_addr.get("uri")
        url_list = play_addr.get("url_list") or []

        qualities: list[dict] = []

        if bit_rate_list:
            for bit_rate_info in bit_rate_list:
                if not isinstance(bit_rate_info, dict):
                    continue

                play_addr_br = bit_rate_info.get("play_addr") or {}
                url_list_br = play_addr_br.get("url_list") or []
                bit_rate = bit_rate_info.get("bit_rate", 0)
                gear_name = bit_rate_info.get("gear_name", "")

                ratio = ""
                quality_type = bit_rate_info.get("quality_type")
                if isinstance(quality_type, dict):
                    ratio = quality_type.get("name", "")
                elif isinstance(quality_type, (int, str)):
                    quality_str = str(quality_type)
                    ratio_match = re.search(r"(\d+p)", quality_str.lower())
                    if ratio_match:
                        ratio = ratio_match.group(1)

                if not ratio and gear_name:
                    ratio_match = re.search(r"(\d+p)", gear_name.lower())
                    if ratio_match:
                        ratio = ratio_match.group(1)

                if not ratio:
                    if bit_rate >= 2000000:
                        ratio = "1080p"
                    elif bit_rate >= 1000000:
                        ratio = "720p"
                    elif bit_rate >= 500000:
                        ratio = "540p"
                    else:
                        ratio = "480p"

                if url_list_br:
                    for url in url_list_br:
                        nwm_url = url.replace("playwm", "play")
                        quality_label = (
                            f"{ratio} ({bit_rate // 1000}Kbps)"
                            if bit_rate
                            else ratio
                        )
                        qualities.append(
                            {
                                "url": nwm_url,
                                "ratio": ratio,
                                "bit_rate": bit_rate,
                                "quality_label": quality_label,
                                "gear_name": gear_name,
                            }
                        )

        if not qualities and url_list:
            for url in url_list:
                nwm_url = url.replace("playwm", "play")
                ratio_match = re.search(r"ratio=(\d+p)", url.lower())
                ratio = ratio_match.group(1) if ratio_match else "1080p"
                qualities.append(
                    {
                        "url": nwm_url,
                        "ratio": ratio,
                        "bit_rate": 0,
                        "quality_label": ratio,
                        "gear_name": "",
                    }
                )

        if not qualities and uri:
            for ratio in ["1080p", "720p", "540p", "480p", "360p"]:
                nwm_url = (
                    f"https://aweme.snssdk.com/aweme/v1/play/"
                    f"?video_id={uri}&ratio={ratio}&line=0"
                )
                qualities.append(
                    {
                        "url": nwm_url,
                        "ratio": ratio,
                        "bit_rate": 0,
                        "quality_label": ratio,
                        "gear_name": "",
                    }
                )

        seen_urls: set[str] = set()
        unique_qualities: list[dict] = []
        for q in qualities:
            if q["url"] not in seen_urls:
                seen_urls.add(q["url"])
                unique_qualities.append(q)

        def sort_key(q: dict) -> tuple[int, int]:
            ratio_order = {
                "1080p": 5,
                "720p": 4,
                "540p": 3,
                "480p": 2,
                "360p": 1,
            }
            return (q["bit_rate"], ratio_order.get(q["ratio"], 0))

        unique_qualities.sort(key=sort_key, reverse=True)

        return unique_qualities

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

        response = requests.get(url, headers=headers, stream=True, timeout=30)
        response.raise_for_status()

        with open(save_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        return save_path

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
