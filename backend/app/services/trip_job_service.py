"""In-memory background job tracking for trip planning."""

from copy import deepcopy
from threading import Lock
from typing import Dict
from uuid import uuid4

from ..agents.trip_planner_agent import get_trip_planner_agent
from ..models.schemas import TripPlanJobStatus, TripRequest


class TripJobService:
    def __init__(self):
        self._jobs: Dict[str, TripPlanJobStatus] = {}
        self._lock = Lock()

    def create(self, request: TripRequest) -> str:
        job_id = uuid4().hex
        with self._lock:
            self._jobs[job_id] = TripPlanJobStatus(
                job_id=job_id,
                status="pending",
                progress=0,
                message="任务已创建",
            )
        return job_id

    def get(self, job_id: str) -> TripPlanJobStatus:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError("旅行规划任务不存在")
            return deepcopy(job)

    async def run(self, job_id: str, request: TripRequest):
        self._update(job_id, status="running", progress=5, message="正在初始化 LangChain 工作流")
        try:
            plan = await get_trip_planner_agent().plan_trip(
                request,
                progress_callback=lambda progress, message: self._update(
                    job_id,
                    status="running",
                    progress=progress,
                    message=message,
                ),
            )
            self._update(
                job_id,
                status="completed",
                progress=100,
                message="旅行计划生成完成",
                data=plan,
            )
        except Exception as exc:
            self._update(job_id, status="failed", message="旅行计划生成失败", error=str(exc))

    def _update(self, job_id: str, **changes):
        with self._lock:
            self._jobs[job_id] = self._jobs[job_id].model_copy(update=changes)


_trip_job_service = TripJobService()


def get_trip_job_service() -> TripJobService:
    return _trip_job_service

