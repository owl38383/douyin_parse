"""Cxzja short-video parsing fallback client."""

from __future__ import annotations

from typing import Any

from .base import BaseCrawler
from .bugpk import BugPkShortVideoCrawler


class CxzjaShortVideoCrawler:
    """Fetch watermark-free video data from the configured Cxzja fallback API."""

    endpoint = "https://api.cxzja.cn/api/dyyh"

    def __init__(self, token: str) -> None:
        self.token = token.strip()

    async def fetch_video(self, source_url: str) -> dict[str, Any]:
        if not self.token:
            raise RuntimeError("未配置残像 API Token")

        async with BaseCrawler(
            timeout=30,
            crawler_headers={"Authorization": f"Bearer {self.token}"},
        ) as crawler:
            response = await crawler.fetch_post_form_json(
                self.endpoint,
                {"url": source_url, "mode": "json"},
            )

        if response.get("code") != 200:
            raise RuntimeError(str(response.get("msg") or "残像备用接口返回失败"))
        payload = response.get("data")
        if not isinstance(payload, dict):
            raise RuntimeError("残像备用接口未返回视频数据")
        if payload.get("type") != "video":
            raise RuntimeError(
                f"当前仅支持视频，接口返回类型：{payload.get('type') or '未知'}"
            )
        if not isinstance(payload.get("url"), str) or not payload["url"]:
            raise RuntimeError("残像备用接口未返回下载地址")

        # The service uses the same url/video_backup data shape as BugPk.
        return BugPkShortVideoCrawler._to_aweme_detail(payload)
