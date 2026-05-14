import os
import yaml
from pathlib import Path

class Config:
    def __init__(self, config_path: str = None):
        if config_path is None:
            config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.yaml")
        
        self.config_path = config_path
        self.config = self._load_config()
    
    def _load_config(self) -> dict:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        return self._default_config()
    
    def _default_config(self) -> dict:
        return {
            "TokenManager": {
                "douyin": {
                    "headers": {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
                        "Referer": "https://www.douyin.com/",
                        "Accept-Language": "zh-CN,zh;q=0.9",
                        "Cookie": ""
                    },
                    "proxies": {
                        "http": None,
                        "https": None
                    },
                    "msToken": {
                        "url": "https://www.douyin.com/passport/general/login_guides/verify/?created_sdk_version=2.2.7-beta.6",
                        "magic": "0123456789abcdef",
                        "version": "2.2.7-beta.6",
                        "dataType": "1",
                        "strData": "",
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
                    },
                    "ttwid": {
                        "url": "https://ttwid.bytedance.com/ttwid/union/register/",
                        "data": '{"region":"cn","aid":1768,"needFid":false,"service":"www.ixigua.com","migrate_info":{"ticket":"","source":"node"},"cbUrlProtocol":"https","union":true}'
                    }
                }
            },
            "settings": {
                "max_retries": 3,
                "timeout": 10,
                "max_pages": 20,
                "default_count": 20
            }
        }
    
    def save(self):
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.dump(self.config, f, default_flow_style=False, allow_unicode=True, indent=2)
    
    def get(self, key: str, default=None):
        keys = key.split(".")
        value = self.config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k, default)
            else:
                return default
        return value
    
    def set(self, key: str, value):
        keys = key.split(".")
        config = self.config
        for k in keys[:-1]:
            if k not in config:
                config[k] = {}
            config = config[k]
        config[keys[-1]] = value
        self.save()
