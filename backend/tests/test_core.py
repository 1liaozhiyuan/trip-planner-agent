"""Core parsing and LangChain workflow tests."""

import asyncio
import unittest
from unittest.mock import patch

from app.agents.trip_planner_agent import MultiAgentTripPlanner
from app.models.schemas import (
    DayPlan,
    Hotel,
    Location,
    POIInfo,
    TripPlan,
    TripRequest,
    WeatherInfo,
)
from app.services.amap_service import AmapService, _extract_json_payload, _parse_location
from app.services.trip_job_service import TripJobService


class AmapParserTests(unittest.IsolatedAsyncioTestCase):
    def test_extracts_json_from_markdown(self):
        payload = _extract_json_payload('```json\n{"pois": [{"name": "故宫"}]}\n```')
        self.assertEqual(payload["pois"][0]["name"], "故宫")

    def test_extracts_json_from_langchain_mcp_content_blocks(self):
        payload = _extract_json_payload([
            {"type": "text", "text": '{"pois": [{"name": "故宫"}]}'}
        ])
        self.assertEqual(payload["pois"][0]["name"], "故宫")

    def test_parses_location_string(self):
        location = _parse_location("116.397128,39.916527")
        self.assertAlmostEqual(location.longitude, 116.397128)
        self.assertAlmostEqual(location.latitude, 39.916527)

    async def test_parses_poi_search_response(self):
        service = make_amap_service(
            maps_text_search='{"pois": [{"id": "B1", "name": "故宫", "type": "景点", '
            '"address": "北京市东城区", "location": "116.397128,39.916527"}]}'
        )
        pois = await service.search_poi("故宫", "北京")
        self.assertEqual(pois[0].name, "故宫")

    async def test_parses_nested_weather_casts(self):
        service = make_amap_service(
            maps_weather='{"forecasts": [{"casts": [{"date": "2026-06-01", '
            '"dayweather": "晴", "nightweather": "多云", "daytemp": "28", '
            '"nighttemp": "18", "daywind": "南", "daypower": "1-3"}]}]}'
        )
        weather = await service.get_weather("北京")
        self.assertEqual(weather[0].day_temp, 28)

    async def test_geocodes_poi_when_text_search_omits_location(self):
        service = make_amap_service(
            maps_text_search='{"pois": [{"id": "B1", "name": "故宫", "address": "景山前街4号"}]}',
            maps_geo='{"geocodes": [{"location": "116.397128,39.916527"}]}',
        )
        pois = await service.search_poi("故宫", "北京")
        self.assertEqual(pois[0].name, "故宫")
        self.assertAlmostEqual(pois[0].location.longitude, 116.397128)


class PlannerWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_generates_plan_with_real_weather(self):
        request = make_request()
        planner = MultiAgentTripPlanner.__new__(MultiAgentTripPlanner)
        planner.amap_service = FakeAmapService()
        planner._planner_chain = FakePlannerChain()
        plan = await planner.plan_trip(request)
        self.assertEqual(plan.city, "北京")
        self.assertEqual(plan.weather_info[0].day_weather, "晴")

    async def test_tracks_background_job_progress(self):
        service = TripJobService()
        request = make_request()
        job_id = service.create(request)
        with patch(
            "app.services.trip_job_service.get_trip_planner_agent",
            return_value=FakePlanner(),
        ):
            await service.run(job_id, request)
        job = service.get(job_id)
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.progress, 100)


class FakeTool:
    def __init__(self, response):
        self.response = response

    async def ainvoke(self, _arguments):
        return self.response


def make_amap_service(**responses):
    service = AmapService.__new__(AmapService)
    service.client = None
    service._tools = {name: FakeTool(response) for name, response in responses.items()}
    service._invoke_lock = asyncio.Lock()
    service._geocode_cache = {}
    return service


def make_request():
    return TripRequest(
        city="北京",
        start_date="2026-06-01",
        end_date="2026-06-01",
        travel_days=1,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=["历史文化"],
    )


def make_poi(name: str, poi_type: str = "景点"):
    return POIInfo(
        id=name,
        name=name,
        type=poi_type,
        address="测试地址",
        location=Location(longitude=116.1, latitude=39.1),
    )


class FakeAmapService:
    async def search_poi(self, keyword, _city):
        if keyword == "酒店":
            return [make_poi("测试酒店", "酒店")]
        return [make_poi("故宫")]

    async def get_weather(self, _city):
        return [WeatherInfo(date="2026-06-01", day_weather="晴")]


class FakePlannerChain:
    async def ainvoke(self, _payload):
        return TripPlan(
            city="北京",
            start_date="2026-06-01",
            end_date="2026-06-01",
            days=[DayPlan(
                date="2026-06-01",
                day_index=0,
                description="测试行程",
                transportation="公共交通",
                accommodation="经济型酒店",
                hotel=Hotel(name="测试酒店"),
            )],
            overall_suggestions="测试建议",
        )


class FakePlanner:
    async def plan_trip(self, request, progress_callback):
        progress_callback(75, "正在生成计划")
        return TripPlan(
            city=request.city,
            start_date=request.start_date,
            end_date=request.end_date,
            days=[],
            overall_suggestions="测试建议",
        )


if __name__ == "__main__":
    unittest.main()
