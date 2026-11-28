from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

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


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def serve_dashboard():
    dashboard_path = Path(__file__).parent / "static" / "dashboard.html"
    return HTMLResponse(content=dashboard_path.read_text(encoding="utf-8"))


app.include_router(api_router, prefix=settings.API_V1_STR)