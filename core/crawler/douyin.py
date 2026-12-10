"""Douyin API crawler module."""

from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlencode, quote, unquote

from .base import BaseCrawler
from ..algorithm import (
    ABogus,
    XBogus,
    AwemeIdFetcher,
    SecUserIdFetcher,
    WebCastIdFetcher,
)
from ..config import Config

DEFAULT_PARAMS: dict[str, str] = {
    "device_platform": "webapp",
    "aid": "6383",
    "channel": "channel_pc_web",
    "pc_client_type": "1",
    "version_code": "290100",
    "version_name": "29.1.0",
    "cookie_enabled": "true",
    "browser_language": "zh-CN",
    "browser_platform": "Win32",
    "browser_name": "Chrome",
    "browser_version": "130.0.0.0",
    "browser_online": "true",
    "engine_name": "Blink",
    "engine_version": "130.0.0.0",
    "os_name": "Windows",
    "os_version": "10",
    "platform": "PC",
}


class DouyinAPICrawler:
    """Crawler for Douyin API endpoints."""

    def __init__(self) -> None:
        self.config = Config()
        self.user_agent = self.config.get(
            "TokenManager.douyin.headers.User-Agent"
        )
        self.cookie = self.config.get(
            "TokenManager.douyin.headers.Cookie", ""
        )
        configured_ms_token = self.config.get(
            "TokenManager.douyin.msToken.value", ""
        )
        self.ms_token = str(configured_ms_token or "").strip()
        if not self.ms_token:
            self.ms_token = self._extract_ms_token_from_cookie(self.cookie)

        self.base_urls = {
            "douyin": "https://www.douyin.com",
            "iesdouyin": "https://www.iesdouyin.com",
            "live": "https://live.douyin.com",
            "live2": "https://webcast.amemv.com",
        }

        self.endpoints = {
            "post_detail": f"{self.base_urls['douyin']}/aweme/v1/web/aweme/detail/",
            "user_post": f"{self.base_urls['douyin']}/aweme/v1/web/aweme/post/",
            "user_like": f"{self.base_urls['douyin']}/aweme/v1/web/aweme/favorite/",
            "user_collection": f"{self.base_urls['douyin']}/aweme/v1/web/aweme/listcollection/",
            "user_mix": f"{self.base_urls['douyin']}/aweme/v1/web/mix/aweme/",
            "user_detail": f"{self.base_urls['douyin']}/aweme/v1/web/user/profile/other/",
            "user_following": f"{self.base_urls['douyin']}/aweme/v1/web/user/following/list/",
            "user_follower": f"{self.base_urls['douyin']}/aweme/v1/web/user/follower/list/",
            "live_info": f"{self.base_urls['live']}/webcast/room/web/enter/",
            "live_info_room": f"{self.base_urls['live2']}/webcast/room/reflow/info/",
            "live_gift_rank": f"{self.base_urls['live']}/webcast/ranklist/audience/",
            "post_comment": f"{self.base_urls['douyin']}/aweme/v1/web/comment/list/",
            "post_comment_reply": f"{self.base_urls['douyin']}/aweme/v1/web/comment/list/reply/",
            "general_search": f"{self.base_urls['douyin']}/aweme/v1/web/general/search/single/",
            "video_search": f"{self.base_urls['douyin']}/aweme/v1/web/search/item/",
            "user_search": f"{self.base_urls['douyin']}/aweme/v1/web/discover/search/",
            "live_search": f"{self.base_urls['douyin']}/aweme/v1/web/live/search/",
            "hot_search": f"{self.base_urls['douyin']}/aweme/v1/web/hot/search/list/",
            "post_related": f"{self.base_urls['douyin']}/aweme/v1/web/aweme/related/",
            "post_danmaku": f"{self.base_urls['douyin']}/aweme/v1/web/danmaku/get_v2/",
        }

    def _get_headers(self, extra_cookie: Optional[str] = None) -> dict[str, str]:
        headers: dict[str, str] = {
            "User-Agent": self.user_agent,
            "Referer": "https://www.douyin.com/",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        cookie = extra_cookie or self.cookie
        if cookie:
            headers["Cookie"] = cookie
        return headers

    @staticmethod
    def _extract_ms_token_from_cookie(cookie: str) -> str:
        """Read msToken from a browser Cookie string without logging it."""
        match = re.search(r"(?:^|;\s*)msToken=([^;]*)", cookie or "")
        return unquote(match.group(1)).strip() if match else ""

    def _with_ms_token(self, params: dict[str, Any]) -> dict[str, Any]:
        """Return request parameters with the current user-session msToken."""
        request_params = params.copy()
        if self.ms_token and not request_params.get("msToken"):
            request_params["msToken"] = self.ms_token
        return request_params

    def _build_url_with_abogus(
        self, endpoint: str, params: dict[str, str]
    ) -> str:
        request_params = self._with_ms_token(params)
        try:
            abogus = ABogus()
            a_bogus = abogus.get_value(request_params)
            request_params["a_bogus"] = quote(a_bogus, safe="")
        except Exception:
            pass

        separator = "&" if "?" in endpoint else "?"
        return f"{endpoint}{separator}{urlencode(request_params)}"

    def _build_url_with_xbogus(
        self, endpoint: str, params: dict[str, str]
    ) -> str:
        request_params = self._with_ms_token(params)
        try:
            param_str = "&".join(
                [f"{k}={v}" for k, v in request_params.items()]
            )
            xbogus = XBogus(self.user_agent)
            xb_result = xbogus.getXBogus(param_str)
            separator = "&" if "?" in endpoint else "?"
            return f"{endpoint}{separator}{param_str}&X-Bogus={xb_result[1]}"
        except Exception:
            separator = "&" if "?" in endpoint else "?"
            return f"{endpoint}{separator}{urlencode(request_params)}"

    async def fetch_one_video(self, aweme_id: str) -> dict:
        params = {**DEFAULT_PARAMS, "aweme_id": aweme_id}
        url = self._build_url_with_abogus(self.endpoints["post_detail"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    @staticmethod
    def _pick_highest_bit_rate_entry(video: dict[str, Any]) -> tuple[dict, dict]:
        """Return the most detailed official bitrate entry and its play address."""
        entries = video.get("bit_rate") if isinstance(video, dict) else None
        best: tuple[tuple[int, int, int], dict, dict] | None = None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            address = entry.get("play_addr")
            if not isinstance(address, dict) or not address.get("uri"):
                continue
            try:
                width = int(address.get("width") or entry.get("width") or 0)
                height = int(address.get("height") or entry.get("height") or 0)
                bit_rate = int(entry.get("bit_rate") or 0)
            except (TypeError, ValueError):
                continue
            score = (min(width, height), width * height, bit_rate)
            if best is None or score > best[0]:
                best = (score, entry, address)
        return (best[1], best[2]) if best else ({}, {})

    async def probe_larger_original(self, aweme_id: str) -> dict[str, Any] | None:
        """Return official highest metadata and an optional larger original source.

        The method deliberately never treats a successful redirect as proof of
        original quality.  It promotes the candidate only when its reported
        byte size exceeds the selected official highest-quality bitrate track.
        """
        detail_response = await self.fetch_one_video(aweme_id)
        aweme = detail_response.get("aweme_detail")
        if not isinstance(aweme, dict):
            return None
        video = aweme.get("video")
        if not isinstance(video, dict):
            return None

        entry, address = self._pick_highest_bit_rate_entry(video)
        highest = {
            "width": address.get("width"),
            "height": address.get("height"),
            "bit_rate": entry.get("bit_rate", 0),
        }
        source_uri = address.get("uri") or video.get("play_addr", {}).get("uri")
        try:
            current_size = int(address.get("data_size") or entry.get("data_size") or 0)
        except (TypeError, ValueError):
            current_size = 0
        if not isinstance(source_uri, str) or not source_uri or current_size <= 0:
            return {"highest": highest, "original": None}

        params = {
            **DEFAULT_PARAMS,
            "video_id": source_uri,
            "ratio": "default",
            "line": "0",
            "is_play_url": "1",
            "watermark": "0",
            "source": "PackSourceEnum_PUBLISH",
        }
        play_url = self._build_url_with_abogus(
            "https://www.douyin.com/aweme/v1/play/", params
        )
        async with BaseCrawler(crawler_headers=self._get_headers(), timeout=10) as crawler:
            probe = await crawler.probe_content_length(play_url)
        if not probe:
            return {"highest": highest, "original": None}

        candidate_url, candidate_size = probe
        if candidate_size <= current_size:
            return {"highest": highest, "original": None}
        duration = video.get("duration", 0)
        try:
            duration_ms = int(duration)
            bit_rate = int(candidate_size * 8 * 1000 / duration_ms) if duration_ms > 0 else 0
        except (TypeError, ValueError, ZeroDivisionError):
            bit_rate = 0
        return {
            "highest": highest,
            "original": {
                "url": candidate_url,
                "size": candidate_size,
                "bit_rate": bit_rate,
                "width": address.get("width"),
                "height": address.get("height"),
            },
        }

    async def fetch_user_post_videos(
        self, sec_user_id: str, max_cursor: int = 0, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "sec_user_id": sec_user_id,
            "max_cursor": max_cursor,
            "count": count,
            "locate_query": "false",
            "show_live_replay_strategy": "1",
            "need_time_list": "1",
            "time_list_query": "0",
            "whale_cut_token": "",
            "cut_version": "1",
            "publish_video_strategy_type": "2",
        }
        # Use the signing flow already accepted by the user-profile request.
        # The previous a_bogus request produced the empty response shown in
        # the user-content screen, which then failed JSON decoding.
        url = self._build_url_with_xbogus(self.endpoints["user_post"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_like_videos(
        self, sec_user_id: str, max_cursor: int = 0, count: int = 20
    ) -> dict:
        params = {**DEFAULT_PARAMS, "sec_user_id": sec_user_id, "max_cursor": max_cursor, "count": count}
        url = self._build_url_with_xbogus(self.endpoints["user_like"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_collection_videos(
        self, cookie: str, cursor: int = 0, count: int = 20
    ) -> dict:
        params = {**DEFAULT_PARAMS, "cursor": cursor, "count": count}
        url = self._build_url_with_xbogus(self.endpoints["user_collection"], params)
        headers = self._get_headers(extra_cookie=cookie)

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_post_json(url)

    async def fetch_user_mix_videos(
        self, mix_id: str, cursor: int = 0, count: int = 20
    ) -> dict:
        params = {**DEFAULT_PARAMS, "mix_id": mix_id, "cursor": cursor, "count": count}
        url = self._build_url_with_xbogus(self.endpoints["user_mix"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_profile(self, sec_user_id: str) -> dict:
        params = {**DEFAULT_PARAMS, "sec_user_id": sec_user_id}
        url = self._build_url_with_xbogus(self.endpoints["user_detail"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_following(
        self, sec_user_id: str, offset: int = 0, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "sec_user_id": sec_user_id,
            "offset": offset,
            "count": count,
            "source_type": "4",
            "gps_access": "0",
            "address_book_access": "0",
            "is_top": "1",
        }
        url = self._build_url_with_xbogus(self.endpoints["user_following"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_follower(
        self, sec_user_id: str, offset: int = 0, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "sec_user_id": sec_user_id,
            "offset": offset,
            "count": count,
            "source_type": "1",
            "gps_access": "0",
            "address_book_access": "0",
            "is_top": "1",
        }
        url = self._build_url_with_xbogus(self.endpoints["user_follower"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    @staticmethod
    def extract_webcast_id(value: str) -> str:
        """Return the webcast ID from a live-room URL or a raw numeric ID."""
        candidate = value.strip()
        if candidate.isdigit():
            return candidate

        webcast_id = WebCastIdFetcher.get_webcast_id(candidate)
        if not webcast_id:
            raise ValueError("无法从直播间链接中提取直播间 ID")
        return webcast_id

    async def fetch_live_info(self, webcast_id: str) -> dict:
        """Fetch a live room using either its URL or its webcast ID."""
        webcast_id = self.extract_webcast_id(webcast_id)
        params = {
            "aid": "6383",
            "app_name": "douyin_web",
            "live_id": "1",
            "device_platform": "web",
            "language": "zh-CN",
            "cookie_enabled": "true",
            "screen_width": "1920",
            "screen_height": "1080",
            "browser_language": "zh-CN",
            "browser_platform": "Win32",
            "browser_name": "Edge",
            "browser_version": "119.0.0.0",
            "web_rid": webcast_id,
            "room_id_str": "",
            "enter_from_merge": "web_live",
            "enter_method": "web_card",
            "is_need_double_stream": "false",
        }
        url = self._build_url_with_xbogus(self.endpoints["live_info"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_live_info_by_room_id(self, room_id: str) -> dict:
        params = {
            "type_id": "0",
            "live_id": "1",
            "room_id": room_id,
            "sec_user_id": "",
            "version_code": "99.99.99",
            "app_id": "1128",
        }
        url = self._build_url_with_xbogus(self.endpoints["live_info_room"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_live_gift_rank(
        self, room_id: str, rank_type: int = 30
    ) -> dict:
        params = {**DEFAULT_PARAMS, "room_id": room_id, "rank_type": rank_type}
        url = self._build_url_with_xbogus(self.endpoints["live_gift_rank"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_video_comments(
        self, aweme_id: str, cursor: int = 0, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "aweme_id": aweme_id,
            "cursor": cursor,
            "count": count,
            "item_type": "0",
            "insert_ids": "",
            "whale_cut_token": "",
            "cut_version": "1",
            "rcFT": "",
        }
        url = self._build_url_with_xbogus(self.endpoints["post_comment"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_video_comments_reply(
        self, item_id: str, comment_id: str, cursor: int = 0, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "item_id": item_id,
            "comment_id": comment_id,
            "cursor": cursor,
            "count": count,
            "item_type": "0",
        }
        url = self._build_url_with_xbogus(self.endpoints["post_comment_reply"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_hot_search(self) -> dict:
        params = {**DEFAULT_PARAMS}
        url = self._build_url_with_xbogus(self.endpoints["hot_search"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_related_videos(
        self, aweme_id: str, count: int = 20
    ) -> dict:
        params = {
            **DEFAULT_PARAMS,
            "aweme_id": aweme_id,
            "count": count,
            "filterGids": "",
            "awemePcRecRawData": "{}",
            "sub_channel_id": "3",
        }
        url = self._build_url_with_xbogus(self.endpoints["post_related"], params)
        headers = self._get_headers()

        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)
