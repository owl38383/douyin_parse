"""Client for the Cxzja short-video aggregation API."""

from __future__ import annotations

from typing import Any

from .base import BaseCrawler


class CxzjaVideoAggregationCrawler:
    """Parse supported platform share URLs through Cxzja's ``videojh`` API."""

    endpoint = "https://api.cxzja.cn/api/videojh"
    def __init__(self, token: str) -> None:
        self.token = token.strip()

    async def fetch_media(self, source_url: str) -> dict[str, Any]:
        source_url = source_url.strip()
        if not source_url:
            raise ValueError("请输入分享链接")
        if not self.token:
            raise RuntimeError("未配置解析凭证，请先完成本地设置。")

        async with BaseCrawler(
            timeout=30,
            crawler_headers={"Authorization": f"Bearer {self.token}"},
        ) as crawler:
            response = await crawler.fetch_post_form_json(
                self.endpoint, {"url": source_url, "mode": "json"}
            )

        if response.get("code") != 200:
            message = str(response.get("msg") or "残像聚合接口请求失败")
            raise RuntimeError(self._error_message(response.get("code"), message))
        payload = response.get("data")
        if not isinstance(payload, dict):
            raise RuntimeError("残像聚合接口未返回有效作品数据")

        video_url = payload.get("video_url")
        video_url = video_url.strip() if isinstance(video_url, str) else ""
        image_list = payload.get("image_list")
        image_urls = [
            item.strip() for item in image_list
            if isinstance(item, str) and item.strip()
        ] if isinstance(image_list, list) else []
        if not video_url and not image_urls:
            raise RuntimeError("接口未返回可下载的视频或图集地址")

        author = payload.get("author")
        author = author if isinstance(author, dict) else {}
        media_type = "视频" if video_url else "图集"
        return {
            "media_id": str(payload.get("video_id") or payload.get("aweme_id") or ""),
            "platform": str(payload.get("platform") or "未知平台"),
            "title": str(payload.get("title") or ""),
            "author": str(author.get("nickname") or ""),
            "cover_url": str(payload.get("cover_url") or ""),
            "video_url": video_url,
            "image_urls": image_urls,
            "media_type": media_type,
            "message": str(response.get("msg") or "成功"),
        }

    @staticmethod
    def _error_message(code: object, message: str) -> str:
        code_messages = {
            504: "缺少 Token", 505: "Token 不存在", 506: "Token 已被封禁",
            507: "Token 额度不足", 508: "今日 Token 请求已达上限",
            509: "当前 IP 不在 Token 白名单内", 510: "Token 无权使用该接口",
            511: "请求频率过高，请稍后重试", 514: "今日该接口请求次数已达上限",
            515: "该接口需要会员 Token", 518: "该接口需要实名认证",
            519: "当前 Token 今日请求次数已达上限", 520: "当前 Token 已被禁止使用",
        }
        try:
            normalized_code = int(code)
        except (TypeError, ValueError):
            return message
        detail = code_messages.get(normalized_code)
        return f"{detail}（{message}）" if detail else message
