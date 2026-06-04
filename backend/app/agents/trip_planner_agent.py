"""LangChain travel planning workflow."""

import asyncio
import json
from typing import Callable, List, Optional

from langchain_core.prompts import ChatPromptTemplate

from ..models.schemas import Attraction, TripPlan, TripRequest
from ..services.amap_service import get_amap_service
from ..services.llm_service import get_llm

PLANNER_SYSTEM_PROMPT = """你是一名专业旅行规划师。
请根据用户需求以及高德地图 MCP 返回的真实景点、酒店和天气数据，生成可执行的旅行计划。

必须遵守以下规则：
1. 仅使用输入中提供的真实 POI 名称、地址和坐标，不得虚构景点或坐标。
2. 每天安排 2 至 3 个景点，并考虑位置与游览时间。
3. 每天提供早餐、午餐和晚餐建议。
4. 每天推荐一个输入中存在的酒店。
5. weather_info 覆盖旅行日期范围内可获取的天气信息。
6. 提供景点、酒店、餐饮、交通和总预算。
7. days 中的 day_index 从 0 开始连续递增。
"""

PLANNER_USER_PROMPT = """请生成旅行计划。

用户需求：
{request_json}

真实景点 POI：
{attractions_json}

真实酒店 POI：
{hotels_json}

真实天气：
{weather_json}
"""


class MultiAgentTripPlanner:
    """LangChain workflow: MCP retrieval followed by structured LLM planning."""

    workflow_steps = ["attraction-search", "weather-query", "hotel-search", "structured-planner"]

    def __init__(self):
        self.amap_service = get_amap_service()
        self._planner_chain = None

    def _get_planner_chain(self):
        if self._planner_chain is None:
            prompt = ChatPromptTemplate.from_messages([
                ("system", PLANNER_SYSTEM_PROMPT),
                ("human", PLANNER_USER_PROMPT),
            ])
            self._planner_chain = prompt | get_llm().with_structured_output(TripPlan)
        return self._planner_chain

    async def plan_trip(
        self,
        request: TripRequest,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> TripPlan:
        def report(progress: int, message: str):
            if progress_callback:
                progress_callback(progress, message)

        report(10, "正在通过高德 MCP 搜索真实景点")
        attraction_task = self._search_attractions(request)
        report(30, "正在通过高德 MCP 查询目的地天气")
        weather_task = self.amap_service.get_weather(request.city)
        report(50, "正在通过高德 MCP 搜索住宿方案")
        hotel_task = self.amap_service.search_poi("酒店", request.city)
        attractions, weather, hotels = await asyncio.gather(
            attraction_task,
            weather_task,
            hotel_task,
        )
        if not attractions:
            raise ValueError("高德地图没有返回可用景点，请调整目的地或偏好后重试")
        if not hotels:
            raise ValueError("高德地图没有返回可用酒店，请调整目的地后重试")

        report(75, "正在使用 LangChain 结构化输出生成每日行程和预算")
        plan = await self._get_planner_chain().ainvoke({
            "request_json": request.model_dump_json(indent=2),
            "attractions_json": self._to_json(attractions),
            "hotels_json": self._to_json(hotels),
            "weather_json": self._to_json(weather),
        })
        for index, day in enumerate(plan.days):
            day.day_index = index
        if weather:
            plan.weather_info = weather
        report(100, "旅行计划生成完成")
        return plan

    async def _search_attractions(self, request: TripRequest):
        preference_keywords = {
            "历史文化": ["博物馆", "古迹", "历史建筑"],
            "自然风光": ["公园", "风景区"],
            "美食": ["特色街区", "步行街"],
            "购物": ["步行街", "商业街"],
            "艺术": ["美术馆", "艺术馆"],
            "休闲": ["公园", "景区"],
        }
        keywords = []
        for preference in request.preferences:
            keywords.extend(preference_keywords.get(preference, [preference]))
        keywords.extend(["博物馆", "公园", "景区"])
        keywords = list(dict.fromkeys(keywords))
        results = await asyncio.gather(*[
            self.amap_service.search_poi(keyword, request.city)
            for keyword in keywords[:6]
        ])
        unique = {}
        for pois in results:
            for poi in pois:
                unique[poi.id or poi.name] = poi
        return list(unique.values())

    @staticmethod
    def _to_json(items) -> str:
        return json.dumps(
            [item.model_dump() for item in items],
            ensure_ascii=False,
            indent=2,
        )

    async def replace_attraction(
        self,
        plan: TripPlan,
        day_index: int,
        attraction_index: int,
        reason: str = "",
        preferences: Optional[List[str]] = None,
    ) -> TripPlan:
        if day_index >= len(plan.days):
            raise ValueError("天数索引超出范围")
        day = plan.days[day_index]
        if attraction_index >= len(day.attractions):
            raise ValueError("景点索引超出范围")

        old_attraction = day.attractions[attraction_index]
        rainy_keywords = ("下雨", "雨天", "室内", "天气不好")
        if any(word in reason for word in rainy_keywords):
            search_keywords = ["博物馆", "美术馆", "科技馆", "文化馆", "展览馆", "图书馆", "商场", "室内景点"]
        else:
            search_keywords = [
                next(iter(preferences or []), "") or old_attraction.category or "景点",
                "旅游景点",
                "风景名胜",
                "公园",
                "文化景点",
                "历史建筑",
            ]

        all_existing_names = {
            attraction.name
            for current_day in plan.days
            for attraction in current_day.attractions
        }
        replacement = None
        fallback = None
        for keyword in dict.fromkeys(search_keywords):
            pois = await self.amap_service.search_poi(keyword, plan.city)
            replacement = next((poi for poi in pois if poi.name not in all_existing_names), None)
            fallback = fallback or next((poi for poi in pois if poi.name != old_attraction.name), None)
            if replacement:
                break
        replacement = replacement or fallback
        if not replacement:
            raise ValueError("没有找到合适的替换地点，请调整偏好后重试")

        replacement_description = replacement.description
        if not replacement_description:
            place_type = replacement.type or "景点"
            address_text = f"，位于{replacement.address}" if replacement.address else ""
            reason_text = f"本次根据“{reason}”进行局部替换，" if reason else ""
            replacement_description = (
                f"{reason_text}{replacement.name}是{plan.city}的{place_type}{address_text}，"
                f"适合作为第{day_index + 1}天的替换游览点。"
            )

        day.attractions[attraction_index] = Attraction(
            name=replacement.name,
            address=replacement.address,
            location=replacement.location,
            visit_duration=old_attraction.visit_duration,
            description=replacement_description,
            category=replacement.type,
            rating=replacement.rating,
            poi_id=replacement.id,
            ticket_price=0,
        )
        if plan.budget:
            plan.budget.total_attractions = sum(
                attraction.ticket_price
                for current_day in plan.days
                for attraction in current_day.attractions
            )
            plan.budget.total = (
                plan.budget.total_attractions
                + plan.budget.total_hotels
                + plan.budget.total_meals
                + plan.budget.total_transportation
            )
        return plan


_trip_planner_agent = None


def get_trip_planner_agent() -> MultiAgentTripPlanner:
    global _trip_planner_agent
    if _trip_planner_agent is None:
        _trip_planner_agent = MultiAgentTripPlanner()
    return _trip_planner_agent
