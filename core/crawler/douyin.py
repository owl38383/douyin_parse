import asyncio
import os
from urllib.parse import urlencode
from .base import BaseCrawler
from ..algorithm import ABogus, XBogus, AwemeIdFetcher, SecUserIdFetcher
from ..config import Config

class DouyinAPICrawler:
    def __init__(self):
        self.config = Config()
        self.user_agent = self.config.get("TokenManager.douyin.headers.User-Agent")
        self.cookie = self.config.get("TokenManager.douyin.headers.Cookie", "")
        
        self.base_urls = {
            "douyin": "https://www.douyin.com",
            "iesdouyin": "https://www.iesdouyin.com",
            "live": "https://live.douyin.com",
            "live2": "https://webcast.amemv.com"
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
            "post_danmaku": f"{self.base_urls['douyin']}/aweme/v1/web/danmaku/get_v2/"
        }

    def _get_headers(self, extra_cookie: str = None) -> dict:
        headers = {
            "User-Agent": self.user_agent,
            "Referer": "https://www.douyin.com/",
            "Accept-Language": "zh-CN,zh;q=0.9"
        }
        cookie = extra_cookie or self.cookie
        if cookie:
            headers["Cookie"] = cookie
        return headers

    def _build_url_with_abogus(self, endpoint: str, params: dict) -> str:
        try:
            abogus = ABogus()
            params_copy = params.copy()
            params_copy["msToken"] = ""
            a_bogus = abogus.get_value(params_copy)
            from urllib.parse import quote
            a_bogus_encoded = quote(a_bogus, safe="")
            params["a_bogus"] = a_bogus_encoded
        except Exception:
            pass
        
        separator = "&" if "?" in endpoint else "?"
        return f"{endpoint}{separator}{urlencode(params)}"

    def _build_url_with_xbogus(self, endpoint: str, params: dict) -> str:
        try:
            param_str = "&".join([f"{k}={v}" for k, v in params.items()])
            xbogus = XBogus(self.user_agent)
            xb_result = xbogus.getXBogus(param_str)
            separator = "&" if "?" in endpoint else "?"
            return f"{endpoint}{separator}{param_str}&X-Bogus={xb_result[1]}"
        except Exception:
            separator = "&" if "?" in endpoint else "?"
            return f"{endpoint}{separator}{urlencode(params)}"

    async def fetch_one_video(self, aweme_id: str) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "aweme_id": aweme_id,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_abogus(self.endpoints["post_detail"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_post_videos(self, sec_user_id: str, max_cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "sec_user_id": sec_user_id,
            "max_cursor": max_cursor,
            "count": count,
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
            "locate_query": "false",
            "show_live_replay_strategy": "1",
            "need_time_list": "1",
            "time_list_query": "0",
            "whale_cut_token": "",
            "cut_version": "1",
            "publish_video_strategy_type": "2"
        }
        
        url = self._build_url_with_abogus(self.endpoints["user_post"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_like_videos(self, sec_user_id: str, max_cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "sec_user_id": sec_user_id,
            "max_cursor": max_cursor,
            "count": count,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_abogus(self.endpoints["user_like"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_collection_videos(self, cookie: str, cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "cursor": cursor,
            "count": count,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["user_collection"], params)
        headers = self._get_headers(extra_cookie=cookie)
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_post_json(url)

    async def fetch_user_mix_videos(self, mix_id: str, cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "mix_id": mix_id,
            "cursor": cursor,
            "count": count,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["user_mix"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_profile(self, sec_user_id: str) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "sec_user_id": sec_user_id,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["user_detail"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_following(self, sec_user_id: str, offset: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "sec_user_id": sec_user_id,
            "offset": offset,
            "count": count,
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
            "source_type": "4",
            "gps_access": "0",
            "address_book_access": "0",
            "is_top": "1"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["user_following"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_user_follower(self, sec_user_id: str, offset: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "sec_user_id": sec_user_id,
            "offset": offset,
            "count": count,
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
            "source_type": "1",
            "gps_access": "0",
            "address_book_access": "0",
            "is_top": "1"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["user_follower"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_live_info(self, webcast_id: str) -> dict:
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
            "is_need_double_stream": "false"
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
            "app_id": "1128"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["live_info_room"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_live_gift_rank(self, room_id: str, rank_type: int = 30) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "room_id": room_id,
            "rank_type": rank_type,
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["live_gift_rank"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_video_comments(self, aweme_id: str, cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "aweme_id": aweme_id,
            "cursor": cursor,
            "count": count,
            "item_type": "0",
            "insert_ids": "",
            "whale_cut_token": "",
            "cut_version": "1",
            "rcFT": "",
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["post_comment"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_video_comments_reply(self, item_id: str, comment_id: str, cursor: int = 0, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "item_id": item_id,
            "comment_id": comment_id,
            "cursor": cursor,
            "count": count,
            "item_type": "0",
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["post_comment_reply"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_hot_search(self) -> dict:
        params = {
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["hot_search"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def fetch_related_videos(self, aweme_id: str, count: int = 20) -> dict:
        params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "aweme_id": aweme_id,
            "count": count,
            "filterGids": "",
            "awemePcRecRawData": "{}",
            "sub_channel_id": "3",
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
            "platform": "PC"
        }
        
        url = self._build_url_with_xbogus(self.endpoints["post_related"], params)
        headers = self._get_headers()
        
        async with BaseCrawler(crawler_headers=headers) as crawler:
            return await crawler.fetch_get_json(url)

    async def extract_sec_user_id(self, url: str) -> str:
        return SecUserIdFetcher.get_sec_user_id(url)

    async def extract_aweme_id(self, url: str) -> str:
        return AwemeIdFetcher.get_aweme_id(url)

    async def extract_webcast_id(self, url: str) -> str:
        from ..algorithm import WebCastIdFetcher
        return WebCastIdFetcher.get_webcast_id(url)
