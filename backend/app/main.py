from fastapi import FastAPI

from app.api.v1.api import api_router
from app.core.config import settings

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Backend API for the Urbanix pothole detection and association system.",
    version=settings.VERSION,
)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "urbanix-backend",
        "version": settings.VERSION,
    }


app.include_router(api_router, prefix=settings.API_V1_STR)