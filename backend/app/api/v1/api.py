from fastapi import APIRouter

from app.api.v1.endpoints import admin, auth, detection, pipeline, reports

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(reports.router, prefix="/reports", tags=["reports"])
api_router.include_router(detection.router, prefix="/detect", tags=["detection"])
api_router.include_router(pipeline.router, prefix="/pipeline", tags=["pipeline"])
