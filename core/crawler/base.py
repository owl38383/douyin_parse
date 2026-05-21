"""Base crawler module for making HTTP requests."""

from __future__ import annotations

from typing import Optional

import httpx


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
        return response.json()

    async def fetch_post_json(
        self, url: str, data: Optional[dict] = None
    ) -> dict:
        if not self._client:
            raise RuntimeError("Crawler not initialized or closed")

        response = await self._client.post(url, json=data)
        response.raise_for_status()
        return response.json()
