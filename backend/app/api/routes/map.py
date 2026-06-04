"""Map service API routes."""

from fastapi import APIRouter, HTTPException, Query

from ...models.schemas import POISearchResponse, RouteRequest, RouteResponse, WeatherResponse
from ...services.amap_service import get_amap_service

router = APIRouter(prefix="/map", tags=["地图服务"])


@router.get("/poi", response_model=POISearchResponse, summary="搜索 POI")
async def search_poi(
    keywords: str = Query(..., description="搜索关键词"),
    city: str = Query(..., description="城市"),
    citylimit: bool = Query(True, description="是否限制在城市范围内"),
):
    try:
        pois = await get_amap_service().search_poi(keywords, city, citylimit)
        return POISearchResponse(success=True, message="POI 搜索成功", data=pois)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"POI 搜索失败: {exc}") from exc


@router.get("/weather", response_model=WeatherResponse, summary="查询天气")
async def get_weather(city: str = Query(..., description="城市")):
    try:
        weather = await get_amap_service().get_weather(city)
        return WeatherResponse(success=True, message="天气查询成功", data=weather)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"天气查询失败: {exc}") from exc


@router.post("/route", response_model=RouteResponse, summary="规划路线")
async def plan_route(request: RouteRequest):
    try:
        route = await get_amap_service().plan_route(
            origin_address=request.origin_address,
            destination_address=request.destination_address,
            origin_city=request.origin_city,
            destination_city=request.destination_city,
            route_type=request.route_type,
        )
        return RouteResponse(success=True, message="路线规划成功", data=route)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"路线规划失败: {exc}") from exc


@router.get("/health", summary="检查地图 MCP 服务")
async def health_check():
    try:
        service = await get_amap_service().initialize()
        return {"status": "healthy", "service": "map-service", "mcp_tools": service.tool_names}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"服务不可用: {exc}") from exc
