"""Configuration management module for Douyin API."""

from __future__ import annotations

import os
from typing import Any, Optional

import yaml


class Config:
    """Manages application configuration loaded from YAML file."""

    def __init__(self, config_path: Optional[str] = None) -> None:
        if config_path is None:
            config_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "config.yaml"
            )

        self._config_path = config_path
        self._config = self._load_config()

    def _load_config(self) -> dict[str, Any]:
        if os.path.exists(self._config_path):
            with open(self._config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        return self._default_config()

    def _default_config(self) -> dict[str, Any]:
        return {
            "TokenManager": {
                "douyin": {
                    "headers": {
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/130.0.0.0 Safari/537.36"
                        ),
                        "Referer": "https://www.douyin.com/",
                        "Accept-Language": "zh-CN,zh;q=0.9",
                        "Cookie": "",
                    },
                    "proxies": {"http": None, "https": None},
                    "msToken": {
                        # A current token copied from the user's own Douyin
                        # browser session.  It is intentionally empty by
                        # default and may also be obtained from Cookie.
                        "value": "",
                        "url": (
                            "https://www.douyin.com/passport/general/"
                            "login_guides/verify/?created_sdk_version=2.2.7-beta.6"
                        ),
                        "magic": "0123456789abcdef",
                        "version": "2.2.7-beta.6",
                        "dataType": "1",
                        "strData": "",
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/130.0.0.0 Safari/537.36"
                        ),
                    },
                    "ttwid": {
                        "url": "https://ttwid.bytedance.com/ttwid/union/register/",
                        "data": (
                            '{"region":"cn","aid":1768,"needFid":false,'
                            '"service":"www.ixigua.com","migrate_info":'
                            '{"ticket":"","source":"node"},"cbUrlProtocol":'
                            '"https","union":true}'
                        ),
                    },
                }
            },
            "settings": {
                "max_retries": 3,
                "timeout": 10,
                "max_pages": 20,
                "default_count": 20,
                "try_original_quality": True,
                "download_quality": "highest",
            },
        }

    def save(self) -> None:
        with open(self._config_path, "w", encoding="utf-8") as f:
            yaml.dump(
                self._config,
                f,
                default_flow_style=False,
                allow_unicode=True,
                indent=2,
            )

    def get(self, key: str, default: Any = None) -> Any:
        keys = key.split(".")
        value: Any = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k, default)
            else:
                return default
        return value

    def set(self, key: str, value: Any) -> None:
        keys = key.split(".")
        config = self._config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
        self.save()
