import httpx
from typing import Optional

class BaseCrawler:
    def __init__(
        self,
        proxies: dict = None,
        crawler_headers: dict = None,
        timeout: int = 10,
        max_retries: int = 3
    ):
        self.proxies = proxies or {}
        self.headers = crawler_headers or {}
        self.timeout = timeout
        self.max_retries = max_retries
        self.client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        transport = httpx.AsyncHTTPTransport(retries=self.max_retries)
        client_kwargs = {
            "transport": transport,
            "timeout": self.timeout,
            "headers": self.headers
        }
        if self.proxies:
            client_kwargs["proxies"] = self.proxies
        self.client = httpx.AsyncClient(**client_kwargs)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.client:
            await self.client.aclose()

    async def fetch_get_json(self, url: str) -> dict:
        if not self.client:
            raise RuntimeError("Crawler not initialized or closed")
        
        response = await self.client.get(url)
        response.raise_for_status()
        return response.json()

    async def fetch_post_json(self, url: str, data: dict = None) -> dict:
        if not self.client:
            raise RuntimeError("Crawler not initialized or closed")
        
        response = await self.client.post(url, json=data)
        response.raise_for_status()
        return response.json()
