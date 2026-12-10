"""Base crawler module for making HTTP requests."""

from __future__ import annotations

import json
import re
from typing import Optional

import httpx


class InvalidJSONResponseError(RuntimeError):
    """Raised when an API response cannot be decoded as JSON."""


class BaseCrawler:
    """Async HTTP crawler with automatic retries and timeout handling."""

    def __init__(
        self,
        proxies: Optional[dict[str, str]] = None,
        crawler_headers: Optional[dict[str, str]] = None,
        timeout: int = 10,
        max_retries: int = 3,
    ) -> None:
        self.proxies = proxies or {}
        self.headers = crawler_headers or {}
        self.timeout = timeout
        self.max_retries = max_retries
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> BaseCrawler:
        transport = httpx.AsyncHTTPTransport(retries=self.max_retries)
        client_kwargs: dict[str, object] = {
            "transport": transport,
            "timeout": self.timeout,
            "headers": self.headers,
        }
        if self.proxies:
            client_kwargs["proxies"] = self.proxies
        self._client = httpx.AsyncClient(**client_kwargs)
        return self

    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[object],
    ) -> None:
        if self._client:
            await self._client.aclose()

    async def fetch_get_json(self, url: str) -> dict:
        if not self._client:
            raise RuntimeError("Crawler not initialized or closed")

        response = await self._client.get(url)
        response.raise_for_status()
        return self._decode_json_response(response)

    async def fetch_post_json(
        self, url: str, data: Optional[dict] = None
    ) -> dict:
        if not self._client:
            raise RuntimeError("Crawler not initialized or closed")

        response = await self._client.post(url, json=data)
        response.raise_for_status()
        return self._decode_json_response(response)

    async def fetch_post_form_json(
        self, url: str, data: Optional[dict] = None
    ) -> dict:
        """POST form data and decode a JSON object response."""
        if not self._client:
            raise RuntimeError("Crawler not initialized or closed")

        response = await self._client.post(url, data=data)
        response.raise_for_status()
        return self._decode_json_response(response)

    async def probe_content_length(self, url: str) -> tuple[str, int] | None:
        """Read a media response's real total size without downloading it."""
        if not self._client:
            raise RuntimeError("Crawler not initialized or closed")

        async with self._client.stream(
            "GET",
            url,
            headers={"Range": "bytes=0-0"},
            follow_redirects=True,
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if not content_type.startswith("video/"):
                return None

            content_range = response.headers.get("content-range", "")
            match = re.search(r"/(\d+)$", content_range)
            if match:
                return str(response.url), int(match.group(1))

            try:
                content_length = int(response.headers.get("content-length", "0"))
            except ValueError:
                return None
            return (str(response.url), content_length) if content_length > 1 else None

    @staticmethod
    def _decode_json_response(response: httpx.Response) -> dict:
        """Decode a JSON API response and report invalid responses clearly.

        Douyin may return an empty response when a request signature or login
        state is rejected.  Passing that response straight to ``response.json``
        exposes a misleading ``Expecting value`` parser error to GUI users.
        """
        try:
            payload = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            content_type = response.headers.get("content-type", "unknown")
            detail = "响应为空" if not response.content.strip() else "响应不是 JSON"
            raise InvalidJSONResponseError(
                f"抖音接口{detail}（HTTP {response.status_code}，"
                f"Content-Type: {content_type}）。请更新 Cookie 后重试。"
            ) from exc

        if not isinstance(payload, dict):
            raise InvalidJSONResponseError(
                f"抖音接口返回了非对象 JSON 数据（HTTP {response.status_code}）。"
            )
        return payload
