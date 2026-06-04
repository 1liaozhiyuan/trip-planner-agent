"""Amap MCP integration implemented with LangChain MCP adapters."""

import asyncio
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from ..config import get_settings
from ..models.schemas import Location, POIInfo, RouteInfo, WeatherInfo


def _extract_json_payload(result: Any) -> Any:
    """Extract JSON from direct values, tool messages, or fenced MCP text."""
    if isinstance(result, dict):
        return result
    if hasattr(result, "content"):
        result = result.content
    if isinstance(result, list):
        if not result:
            return result
        if not all(isinstance(item, dict) and "text" in item for item in result):
            return result
        text_parts = [
            item.get("text", "")
            for item in result
        ]
        result = "\n".join(text_parts)
    text = str(result).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for pattern in (r"```(?:json)?\s*(.*?)```", r"(\{.*\}|\[.*\])"):
        match = re.search(pattern, text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
    raise ValueError("高德地图 MCP 返回了无法解析的数据")


def _walk(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _find_list(payload: Any, *keys: str) -> List[Any]:
    for key in keys:
        for item in _walk(payload):
            if isinstance(item, dict) and isinstance(item.get(key), list):
                return item[key]
    return []


def _parse_location(value: Any) -> Optional[Location]:
    try:
        if isinstance(value, str) and "," in value:
            longitude, latitude = value.split(",", 1)
            return Location(longitude=float(longitude), latitude=float(latitude))
        if isinstance(value, dict):
            longitude = value.get("longitude") or value.get("lng") or value.get("lon")
            latitude = value.get("latitude") or value.get("lat")
            if longitude is not None and latitude is not None:
                return Location(longitude=float(longitude), latitude=float(latitude))
    except (TypeError, ValueError):
        return None
    return None


def _seconds(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _float_or_none(value: Any) -> Optional[float]:
    try:
        if value in (None, "", "[]"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_text(*values: Any) -> Optional[str]:
    for value in values:
        if isinstance(value, str) and value.strip() and value.strip() != "[]":
            return value.strip()
    return None


def _find_uvx_command() -> str:
    """Prefer the uvx executable installed in the active virtual environment."""
    executable_name = "uvx.exe" if sys.platform == "win32" else "uvx"
    venv_uvx = Path(sys.executable).with_name(executable_name)
    if venv_uvx.exists():
        return str(venv_uvx)
    uvx = shutil.which("uvx")
    if uvx:
        return uvx
    raise ValueError("未找到 uvx，请在当前虚拟环境中执行 pip install uv")


class AmapService:
    """Typed wrapper around the LangChain tools exposed by amap-mcp-server."""

    def __init__(self):
        settings = get_settings()
        if not settings.amap_api_key:
            raise ValueError("AMAP_API_KEY 未配置，请在 backend/.env 中填写高德地图密钥")
        self.client = MultiServerMCPClient({
            "amap": {
                "transport": "stdio",
                "command": _find_uvx_command(),
                "args": ["amap-mcp-server"],
                "env": {"AMAP_MAPS_API_KEY": settings.amap_api_key},
            }
        })
        self._tools: Dict[str, Any] = {}
        self._session_context = None
        self._session = None
        self._initialize_lock = asyncio.Lock()
        self._invoke_lock = asyncio.Lock()
        self._geocode_cache: Dict[str, Optional[Location]] = {}

    async def initialize(self):
        if self._tools:
            return self
        async with self._initialize_lock:
            if self._tools:
                return self
            self._session_context = self.client.session("amap")
            self._session = await self._session_context.__aenter__()
            tools = await load_mcp_tools(self._session)
            self._tools = {tool.name: tool for tool in tools}
        return self

    async def close(self):
        if self._session_context:
            await self._session_context.__aexit__(None, None, None)
            self._session_context = None
            self._session = None
            self._tools = {}

    @property
    def tool_names(self) -> List[str]:
        return sorted(self._tools)

    def _find_tool(self, tool_name: str):
        tool = self._tools.get(tool_name)
        if tool:
            return tool
        return next(
            (candidate for name, candidate in self._tools.items() if name.endswith(tool_name)),
            None,
        )

    async def _invoke(self, tool_name: str, arguments: Dict[str, Any]):
        await self.initialize()
        tool = self._find_tool(tool_name)
        if not tool:
            raise ValueError(f"高德 MCP 未提供工具: {tool_name}")
        async with self._invoke_lock:
            return await tool.ainvoke(arguments)

    async def search_poi(self, keywords: str, city: str, citylimit: bool = True) -> List[POIInfo]:
        result = await self._invoke("maps_text_search", {
            "keywords": keywords,
            "city": city,
            "citylimit": str(citylimit).lower(),
        })
        pois = _find_list(_extract_json_payload(result), "pois", "results", "data")
        parsed = []
        for poi in pois[:5]:
            if not isinstance(poi, dict):
                continue
            location = _parse_location(poi.get("location"))
            if not location and poi.get("address"):
                location = await self.geocode(str(poi["address"]), city)
            if not location:
                continue
            biz_ext = poi.get("biz_ext") if isinstance(poi.get("biz_ext"), dict) else {}
            parsed.append(POIInfo(
                id=str(poi.get("id") or poi.get("poi_id") or ""),
                name=str(poi.get("name") or ""),
                type=str(poi.get("type") or poi.get("category") or poi.get("typecode") or "景点"),
                address=str(poi.get("address") or poi.get("formatted_address") or ""),
                location=location,
                tel=str(poi.get("tel")) if poi.get("tel") else None,
                description=_first_text(
                    poi.get("description"),
                    poi.get("intro"),
                    poi.get("tag"),
                    poi.get("business_area"),
                ),
                rating=_float_or_none(poi.get("rating") or biz_ext.get("rating")),
            ))
        return [poi for poi in parsed if poi.name]

    async def get_weather(self, city: str) -> List[WeatherInfo]:
        result = await self._invoke("maps_weather", {"city": city})
        casts = _find_list(_extract_json_payload(result), "casts", "forecasts", "weather_info", "data")
        parsed = []
        for cast in casts:
            if not isinstance(cast, dict):
                continue
            parsed.append(WeatherInfo(
                date=str(cast.get("date") or cast.get("reporttime") or ""),
                day_weather=str(cast.get("dayweather") or cast.get("day_weather") or cast.get("weather") or ""),
                night_weather=str(cast.get("nightweather") or cast.get("night_weather") or ""),
                day_temp=cast.get("daytemp") or cast.get("day_temp") or cast.get("temperature") or 0,
                night_temp=cast.get("nighttemp") or cast.get("night_temp") or 0,
                wind_direction=str(cast.get("daywind") or cast.get("wind_direction") or ""),
                wind_power=str(cast.get("daypower") or cast.get("wind_power") or ""),
            ))
        return [weather for weather in parsed if weather.date]

    async def plan_route(
        self,
        origin_address: str,
        destination_address: str,
        origin_city: Optional[str] = None,
        destination_city: Optional[str] = None,
        route_type: str = "walking",
    ) -> RouteInfo:
        tool_name = {
            "walking": "maps_direction_walking_by_address",
            "driving": "maps_direction_driving_by_address",
            "transit": "maps_direction_transit_integrated_by_address",
        }.get(route_type, "maps_direction_walking_by_address")
        arguments = {
            "origin_address": origin_address,
            "destination_address": destination_address,
        }
        if origin_city:
            arguments["origin_city"] = origin_city
        if destination_city:
            arguments["destination_city"] = destination_city
        payload = _extract_json_payload(await self._invoke(tool_name, arguments))
        route = next(
            (item for item in _walk(payload) if isinstance(item, dict) and ("distance" in item or "duration" in item)),
            None,
        )
        if not route:
            raise ValueError("路线规划结果中没有找到路线数据")
        steps = route.get("steps") if isinstance(route.get("steps"), list) else []
        path = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            for coordinate in str(step.get("polyline") or "").split(";"):
                location = _parse_location(coordinate)
                if location and (not path or location != path[-1]):
                    path.append(location)
        description = "；".join(
            str(step["instruction"]) for step in steps
            if isinstance(step, dict) and step.get("instruction")
        )
        return RouteInfo(
            distance=float(route.get("distance") or 0),
            duration=_seconds(route.get("duration")),
            route_type=route_type,
            description=description or f"{origin_address} 至 {destination_address}",
            path=path,
        )

    async def geocode(self, address: str, city: Optional[str] = None) -> Optional[Location]:
        cache_key = f"{city or ''}:{address}"
        if cache_key in self._geocode_cache:
            return self._geocode_cache[cache_key]
        arguments = {"address": address}
        if city:
            arguments["city"] = city
        payload = _extract_json_payload(await self._invoke("maps_geo", arguments))
        for item in _walk(payload):
            if isinstance(item, dict):
                location = _parse_location(item.get("location"))
                if location:
                    self._geocode_cache[cache_key] = location
                    return location
        self._geocode_cache[cache_key] = None
        return None

    async def get_poi_detail(self, poi_id: str) -> Dict[str, Any]:
        return _extract_json_payload(await self._invoke("maps_search_detail", {"id": poi_id}))


_amap_service = None


def get_amap_service() -> AmapService:
    global _amap_service
    if _amap_service is None:
        _amap_service = AmapService()
    return _amap_service


async def close_amap_service():
    if _amap_service is not None:
        await _amap_service.close()
