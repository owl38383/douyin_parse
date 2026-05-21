"""Utility functions for Douyin API."""

from __future__ import annotations

import json
import random
import re
import string
import time
from typing import Optional
from urllib.parse import urlparse, parse_qs

import requests


def gen_random_str(length: int) -> str:
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))


def get_timestamp() -> int:
    return int(time.time() * 1000)


def extract_valid_urls(urls: list[str]) -> list[str]:
    return [url for url in urls if url and isinstance(url, str) and url.startswith("http")]


def split_filename(filename: str, max_length: int = 50) -> str:
    if len(filename) <= max_length:
        return filename
    return filename[:max_length] + "..."


class AwemeIdFetcher:
    _DOUYIN_VIDEO_URL_PATTERN = re.compile(r"video/([^/?]*)")
    _DOUYIN_VIDEO_URL_PATTERN_NEW = re.compile(r"[?&]vid=(\d+)")
    _DOUYIN_NOTE_URL_PATTERN = re.compile(r"note/([^/?]*)")
    _DOUYIN_DISCOVER_URL_PATTERN = re.compile(r"modal_id=([0-9]+)")
    _SHORT_URL_PATTERN = re.compile(r"https?://v\.douyin\.com/[^/\s]+")

    @classmethod
    def _follow_redirect(cls, url: str) -> str:
        try:
            resp = requests.head(url, allow_redirects=True, timeout=10)
            return resp.url
        except Exception:
            return url

    @classmethod
    def get_aweme_id(cls, url: str) -> Optional[str]:
        if not isinstance(url, str):
            raise TypeError("参数必须是字符串类型")

        match = cls._SHORT_URL_PATTERN.search(url)
        if match:
            short_url = match.group(0)
            real_url = cls._follow_redirect(short_url)
            url = real_url

        for pattern in [
            cls._DOUYIN_VIDEO_URL_PATTERN,
            cls._DOUYIN_VIDEO_URL_PATTERN_NEW,
            cls._DOUYIN_NOTE_URL_PATTERN,
            cls._DOUYIN_DISCOVER_URL_PATTERN,
        ]:
            match = pattern.search(url)
            if match:
                return match.group(1)
        return None

    @classmethod
    def get_all_aweme_id(cls, urls: list[str]) -> list[Optional[str]]:
        return [cls.get_aweme_id(url) for url in urls if cls.get_aweme_id(url)]


class SecUserIdFetcher:
    _DOUYIN_URL_PATTERN = re.compile(r"user/([^/?]*)")
    _REDIRECT_URL_PATTERN = re.compile(r"sec_uid=([^&]*)")

    @classmethod
    def get_sec_user_id(cls, url: str) -> Optional[str]:
        if not isinstance(url, str):
            raise TypeError("参数必须是字符串类型")

        for pattern in [cls._DOUYIN_URL_PATTERN, cls._REDIRECT_URL_PATTERN]:
            match = pattern.search(url)
            if match:
                return match.group(1)
        return None

    @classmethod
    def get_all_sec_user_id(cls, urls: list[str]) -> list[Optional[str]]:
        return [cls.get_sec_user_id(url) for url in urls if cls.get_sec_user_id(url)]


class WebCastIdFetcher:
    _DOUYIN_LIVE_URL_PATTERN = re.compile(r"live/([^/?]*)")
    _DOUYIN_LIVE_URL_PATTERN2 = re.compile(r"http[s]?://live.douyin.com/(\d+)")

    @classmethod
    def get_webcast_id(cls, url: str) -> Optional[str]:
        if not isinstance(url, str):
            raise TypeError("参数必须是字符串类型")

        for pattern in [cls._DOUYIN_LIVE_URL_PATTERN, cls._DOUYIN_LIVE_URL_PATTERN2]:
            match = pattern.search(url)
            if match:
                return match.group(1)
        return None
