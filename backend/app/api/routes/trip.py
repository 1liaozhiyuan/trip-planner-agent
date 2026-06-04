"""Trip planning API routes."""

from fastapi import APIRouter, BackgroundTasks, HTTPException

from ...agents.trip_planner_agent import get_trip_planner_agent
from ...models.schemas import (
    AttractionReplacementRequest,
    AttractionReplacementResponse,
    TripPlanJobResponse,
    TripPlanJobStatus,
    TripPlanResponse,
    TripRequest,
)
from ...services.trip_job_service import get_trip_job_service

router = APIRouter(prefix="/trip", tags=["旅行规划"])


@router.post("/plan", response_model=TripPlanResponse, summary="生成旅行计划")
async def plan_trip(request: TripRequest):
    try:
        plan = await get_trip_planner_agent().plan_trip(request)
        return TripPlanResponse(success=True, message="旅行计划生成成功", data=plan)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成旅行计划失败: {exc}") from exc


@router.post("/jobs", response_model=TripPlanJobResponse, summary="创建异步旅行规划任务")
async def create_plan_job(request: TripRequest, background_tasks: BackgroundTasks):
    service = get_trip_job_service()
    job_id = service.create(request)
    background_tasks.add_task(service.run, job_id, request)
    return TripPlanJobResponse(job_id=job_id, status="pending")


@router.get("/jobs/{job_id}", response_model=TripPlanJobStatus, summary="查询旅行规划任务")
async def get_plan_job(job_id: str):
    try:
        return get_trip_job_service().get(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/replace-attraction", response_model=AttractionReplacementResponse, summary="局部替换景点")
async def replace_attraction(request: AttractionReplacementRequest):
    try:
        plan = await get_trip_planner_agent().replace_attraction(
            request.plan,
            request.day_index,
            request.attraction_index,
            request.reason,
            request.preferences,
        )
        return AttractionReplacementResponse(success=True, message="景点已完成局部重规划", data=plan)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"局部重规划失败: {exc}") from exc


@router.get("/health", summary="检查 LangChain 旅行规划服务")
async def health_check():
    try:
        planner = get_trip_planner_agent()
        await planner.amap_service.initialize()
        return {
            "status": "healthy",
            "service": "langchain-trip-planner",
            "workflow_steps": planner.workflow_steps,
            "mcp_tools": planner.amap_service.tool_names,
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"服务不可用: {exc}") from exc

