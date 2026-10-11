from fastapi import APIRouter

from app.api.v1.endpoints import detection, reports

api_router = APIRouter()
api_router.include_router(reports.router, prefix="/reports", tags=["reports"])
api_router.include_router(detection.router, prefix="/detect", tags=["detection"])
