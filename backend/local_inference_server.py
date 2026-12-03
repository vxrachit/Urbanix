"""
Urbanix Local GPU Inference Microservice
Runs on local workstation (e.g. RTX 5060) on port 8001:
    uvicorn local_inference_server:app --host 127.0.0.1 --port 8001
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import hmac
import logging
import os
from pathlib import Path
import time
from typing import Annotated, Any

import cv2
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, status
import numpy as np
import torch
from ultralytics import YOLO

load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env")
load_dotenv()

logger = logging.getLogger("local_inference_server")
logging.basicConfig(level=logging.INFO)

DEFAULT_MODEL_NAME = "urbanix_yolo11m_832"
DEFAULT_CONF = float(os.getenv("LOCAL_INFER_CONF", "0.378"))
DEFAULT_IMGSZ = int(os.getenv("LOCAL_INFER_IMGSZ", "832"))
DEFAULT_IOU = float(os.getenv("LOCAL_INFER_IOU", "0.45"))


def _resolve_weights_path() -> Path:
    explicit = os.getenv("LOCAL_MODEL_PATH")
    if explicit:
        return Path(explicit)
    candidates = [
        Path("weights/urbanix_yolo11m_best.pt"),
        Path(__file__).resolve().parent / "weights" / "urbanix_yolo11m_best.pt",
        Path(__file__).resolve().parent.parent / "weights" / "urbanix_yolo11m_best.pt",
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def _get_expected_api_key() -> str:
    return os.getenv("LOCAL_INFER_API_KEY") or os.getenv("LOCAL_INFER_SECRET") or ""


def verify_api_key(x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None) -> None:
    expected = _get_expected_api_key()
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


class ModelState:
    model: YOLO | None = None
    device: str | int = "cpu"
    weights_path: Path | None = None
    warmed_up: bool = False


state = ModelState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    weights_path = _resolve_weights_path()
    state.weights_path = weights_path
    use_cuda = torch.cuda.is_available()
    state.device = 0 if use_cuda else "cpu"

    if not weights_path.exists():
        logger.warning("YOLO weights not found at %s. Inference calls will fail until weights are placed.", weights_path)
    else:
        logger.info("Loading YOLO11m weights from %s on device=%s...", weights_path, state.device)
        state.model = YOLO(str(weights_path))
        # Dummy 832x832 warmup pass to eliminate first-request CUDA kernel compilation lag
        dummy = np.zeros((DEFAULT_IMGSZ, DEFAULT_IMGSZ, 3), dtype=np.uint8)
        state.model.predict(
            [dummy],
            imgsz=DEFAULT_IMGSZ,
            conf=DEFAULT_CONF,
            iou=DEFAULT_IOU,
            device=state.device,
            verbose=False,
        )
        state.warmed_up = True
        logger.info("YOLO11m warmup complete (device=%s).", state.device)

    yield
    state.model = None


app = FastAPI(
    title="Urbanix Local GPU Inference Worker",
    version="1.0.0",
    lifespan=lifespan,
)


def _decode_image_bytes(raw_bytes: bytes) -> np.ndarray:
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Failed to decode image buffer via cv2.imdecode.")
    return img


def _format_yolo_results(yolo_results: list[Any]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for frame_idx, res in enumerate(yolo_results):
        detections: list[dict[str, Any]] = []
        boxes = getattr(res, "boxes", None)
        names = getattr(res, "names", {}) or {}
        if boxes is not None and len(boxes) > 0:
            xyxy_list = boxes.xyxy.cpu().tolist()
            conf_list = boxes.conf.cpu().tolist()
            cls_list = boxes.cls.cpu().tolist()
            for xyxy, conf_val, cls_val in zip(xyxy_list, conf_list, cls_list):
                cls_id = int(cls_val)
                class_name = str(names.get(cls_id, "pothole"))
                detections.append(
                    {
                        "bbox_xyxy": [round(float(v), 2) for v in xyxy],
                        "confidence": round(float(conf_val), 4),
                        "class_id": cls_id,
                        "class_name": class_name,
                    }
                )
        formatted.append({"frame_index": frame_idx, "detections": detections})
    return formatted


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok" if state.model is not None else "degraded",
        "model": DEFAULT_MODEL_NAME,
        "weights_loaded": state.model is not None,
        "warmed_up": state.warmed_up,
        "cuda_available": torch.cuda.is_available(),
        "device": str(state.device),
    }


@app.post("/infer/batch", dependencies=[Depends(verify_api_key)])
async def infer_batch(
    frames: Annotated[list[UploadFile], File(description="Batch of JPEG-encoded frames")],
    conf: Annotated[float, Form()] = DEFAULT_CONF,
    imgsz: Annotated[int, Form()] = DEFAULT_IMGSZ,
    iou: Annotated[float, Form()] = DEFAULT_IOU,
) -> dict[str, Any]:
    if state.model is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Model weights not loaded ({state.weights_path}).",
        )
    if not frames:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one frame must be uploaded.",
        )

    imgs: list[np.ndarray] = []
    for idx, frame in enumerate(frames):
        raw = await frame.read()
        try:
            imgs.append(_decode_image_bytes(raw))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid image at batch index {idx}: {exc}",
            ) from None

    t0 = time.perf_counter()
    yolo_results = state.model.predict(
        imgs,
        imgsz=imgsz,
        conf=conf,
        iou=iou,
        device=state.device,
        verbose=False,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "model": DEFAULT_MODEL_NAME,
        "inference_ms_total": round(elapsed_ms, 2),
        "results": _format_yolo_results(yolo_results),
    }


@app.post("/infer/frame", dependencies=[Depends(verify_api_key)])
async def infer_frame(
    frame: Annotated[UploadFile, File(description="Single JPEG-encoded frame")],
    conf: Annotated[float, Form()] = DEFAULT_CONF,
    imgsz: Annotated[int, Form()] = DEFAULT_IMGSZ,
    iou: Annotated[float, Form()] = DEFAULT_IOU,
) -> dict[str, Any]:
    return await infer_batch(frames=[frame], conf=conf, imgsz=imgsz, iou=iou)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
