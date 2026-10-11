from fastapi import FastAPI

app = FastAPI(
    title="Urbanix Backend",
    description="Backend API for the Urbanix pothole detection and association system.",
    version="0.1.0",
)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "urbanix-backend",
        "version": "0.1.0",
    }