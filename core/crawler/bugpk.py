"""BugPk short-video parsing client."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from .base import BaseCrawler


class BugPkShortVideoCrawler:
    """Fetch watermark-free video data from the user-selected BugPk API."""

    endpoint = "https://api.bugpk.com/api/short_videos"

    async def fetch_video(self, source_url: str) -> dict[str, Any]:
        request_url = f"{self.endpoint}?{urlencode({'url': source_url})}"
        async with BaseCrawler(timeout=30) as crawler:
            response = await crawler.fetch_get_json(request_url)

        if response.get("code") != 200:
            raise RuntimeError(str(response.get("msg") or "无水印解析接口返回失败"))
        payload = response.get("data")
        if not isinstance(payload, dict):
            raise RuntimeError("无水印解析接口未返回视频数据")
        if payload.get("type") != "video":
            raise RuntimeError(f"当前仅支持视频，接口返回类型：{payload.get('type') or '未知'}")
        if not isinstance(payload.get("url"), str) or not payload["url"]:
            raise RuntimeError("无水印解析接口未返回下载地址")
        return self._to_aweme_detail(payload)

    @staticmethod
    def _to_aweme_detail(payload: dict[str, Any]) -> dict[str, Any]:
        """Adapt BugPk's response into the application's existing video model."""
        backups = payload.get("video_backup")
        backups = backups if isinstance(backups, list) else []
        # ``data.url`` is an extra recommended route, not a bitrate object.
        # Do not attach a neighbouring backup track's width/height to it:
        # the displayed resolution must always belong to the same bit-rate
        # object as the downloaded URL.
        bit_rate: list[dict[str, Any]] = []
        for item in backups:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            bit_rate.append({
                "bit_rate": item.get("bit_rate", 0),
                "gear_name": item.get("gear_name", ""),
                "video_extra": (
                    f'{{"definition":"{item.get("quality", "")}"}}'
                    if item.get("quality") else ""
                ),
                "play_addr": {
                    "url_list": [item["url"]],
                    "width": item.get("width"),
                    "height": item.get("height"),
                },
            })

        author = payload.get("author") if isinstance(payload.get("author"), dict) else {}
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
        return {
            "aweme_detail": {
                "aweme_id": str(payload.get("video_id") or extra.get("aweme_id") or ""),
                "desc": str(payload.get("title") or payload.get("desc") or ""),
                "author": {
                    "nickname": str(author.get("name") or ""),
                    "uid": str(author.get("id") or ""),
                },
                "statistics": extra.get("statistics") if isinstance(extra.get("statistics"), dict) else {},
                "create_time": extra.get("create_time", 0),
                "video": {
                    "duration": payload.get("duration", 0),
                    "playApi": payload["url"],
                    "cover": {"url_list": [payload["cover"]]} if payload.get("cover") else {},
                    "bit_rate": bit_rate,
                },
            }
        }
