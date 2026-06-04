"""维基百科地点图片服务。"""

from typing import Optional

import requests


class WikimediaService:
    """通过 MediaWiki PageImages API 获取地点对应页面的代表图片。"""

    def __init__(self):
        self.api_url = "https://zh.wikipedia.org/w/api.php"

    def get_exact_page_image(self, place_name: str) -> Optional[str]:
        """仅接受精确标题或重定向页面，避免使用泛化搜索图片。"""
        response = requests.get(
            self.api_url,
            params={
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "redirects": 1,
                "prop": "pageimages",
                "piprop": "original|thumbnail",
                "pithumbsize": 1000,
                "titles": place_name
            },
            headers={"User-Agent": "agent-trip-planner/1.0"},
            timeout=8
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", [])
        if not pages or pages[0].get("missing"):
            return None

        page = pages[0]
        original = page.get("original", {}).get("source")
        thumbnail = page.get("thumbnail", {}).get("source")
        return original or thumbnail


_wikimedia_service = None


def get_wikimedia_service() -> WikimediaService:
    global _wikimedia_service
    if _wikimedia_service is None:
        _wikimedia_service = WikimediaService()
    return _wikimedia_service
