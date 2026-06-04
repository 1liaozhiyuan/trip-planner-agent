"""POI相关API路由"""

from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Any, List, Optional
from ...services.amap_service import get_amap_service
from ...services.wikimedia_service import get_wikimedia_service

router = APIRouter(prefix="/poi", tags=["POI"])
_photo_cache = {}
_photo_sources = {}
_photo_fingerprints = {}
_photo_lock = Lock()


class POIDetailResponse(BaseModel):
    """POI详情响应"""
    success: bool
    message: str
    data: Optional[dict] = None


@router.get(
    "/detail/{poi_id}",
    response_model=POIDetailResponse,
    summary="获取POI详情",
    description="根据POI ID获取详细信息,包括图片"
)
async def get_poi_detail(poi_id: str):
    """
    获取POI详情
    
    Args:
        poi_id: POI ID
        
    Returns:
        POI详情响应
    """
    try:
        amap_service = get_amap_service()
        
        # 调用高德地图POI详情API
        result = await amap_service.get_poi_detail(poi_id)
        
        return POIDetailResponse(
            success=True,
            message="获取POI详情成功",
            data=result
        )
        
    except Exception as e:
        print(f"❌ 获取POI详情失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"获取POI详情失败: {str(e)}"
        )


@router.get(
    "/search",
    summary="搜索POI",
    description="根据关键词搜索POI"
)
async def search_poi(keywords: str, city: str = "北京"):
    """
    搜索POI

    Args:
        keywords: 搜索关键词
        city: 城市名称

    Returns:
        搜索结果
    """
    try:
        amap_service = get_amap_service()
        result = await amap_service.search_poi(keywords, city)

        return {
            "success": True,
            "message": "搜索成功",
            "data": result
        }

    except Exception as e:
        print(f"❌ 搜索POI失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"搜索POI失败: {str(e)}"
        )


@router.get(
    "/photo",
    summary="获取景点图片",
    description="根据高德POI详情获取可信景点图片"
)
async def get_attraction_photo(name: str, city: str = "", poi_id: str = ""):
    """
    获取景点图片

    Args:
        name: 景点名称

    Returns:
        图片URL
    """
    try:
        cache_key = poi_id or f"{city}:{name}"
        with _photo_lock:
            if cache_key in _photo_cache:
                return {
                    "success": True,
                    "message": "获取图片成功",
                    "data": {
                        "name": name,
                        "photo_url": _photo_cache[cache_key],
                        "source": _photo_sources[cache_key]
                    }
                }

        photo_url = None
        source = None

        try:
            photo_url = get_wikimedia_service().get_exact_page_image(name)
            if photo_url and _claim_photo(cache_key, photo_url):
                source = "wikipedia"
            else:
                photo_url = None
        except Exception as exc:
            print(f"⚠️ 百科图片查询失败，将继续查询高德POI图片: {exc}")

        if poi_id or (name and city):
            try:
                amap_service = get_amap_service()
                resolved_poi_id = poi_id or await _resolve_exact_poi_id(amap_service, name, city)
                if resolved_poi_id and not photo_url:
                    detail = await amap_service.get_poi_detail(resolved_poi_id)
                    photo_url = _find_photo_url(detail)
                    if photo_url and _claim_photo(cache_key, photo_url):
                        source = "amap"
                    else:
                        photo_url = None
            except Exception as exc:
                print(f"⚠️ 高德POI图片查询失败，将使用占位图: {exc}")

        if not photo_url:
            source = "placeholder"
        with _photo_lock:
            _photo_cache[cache_key] = photo_url
            _photo_sources[cache_key] = source

        return {
            "success": True,
            "message": "获取图片成功",
            "data": {
                "name": name,
                "photo_url": photo_url,
                "source": source
            }
        }

    except Exception as e:
        print(f"❌ 获取景点图片失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"获取景点图片失败: {str(e)}"
        )


def _find_photo_url(value: Any, in_photo_context: bool = False) -> Optional[str]:
    """从高德 POI 详情中递归提取首张图片。"""
    if isinstance(value, dict):
        for key in ("photo_url", "image_url"):
            url = value.get(key)
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
        if in_photo_context:
            url = value.get("url")
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
        for key, child in value.items():
            photo_url = _find_photo_url(child, in_photo_context or key in {"photos", "images"})
            if photo_url:
                return photo_url
    elif isinstance(value, list):
        for child in value:
            photo_url = _find_photo_url(child, in_photo_context)
            if photo_url:
                return photo_url
    return None


def _photo_fingerprint(url: str) -> str:
    """忽略裁剪参数识别同一张图片。"""
    parsed = urlsplit(url)
    return f"{parsed.netloc.lower()}{parsed.path.rstrip('/')}"


def _claim_photo(cache_key: str, url: str) -> bool:
    """确保同一张图片不会冒充多个地点。"""
    fingerprint = _photo_fingerprint(url)
    with _photo_lock:
        owner = _photo_fingerprints.get(fingerprint)
        if owner and owner != cache_key:
            return False
        _photo_fingerprints[fingerprint] = cache_key
        return True


async def _resolve_exact_poi_id(amap_service, name: str, city: str) -> str:
    """仅在名称精确匹配时使用高德详情图，避免错误关联。"""
    normalized_name = _normalize_poi_name(name)
    pois = await amap_service.search_poi(name, city)
    matched = next(
        (poi for poi in pois if _normalize_poi_name(poi.name) == normalized_name),
        None
    )
    return matched.id if matched else ""


def _normalize_poi_name(name: str) -> str:
    return "".join(name.split()).lower()
