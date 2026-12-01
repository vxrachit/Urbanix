from __future__ import annotations

from datetime import datetime, timezone
import io
import logging
from typing import Any, Iterator
import uuid

from fastapi import Depends
from geoalchemy2.elements import WKTElement
from PIL import Image
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models.report import Report
from app.schemas.detection import BoxXYXY, DetectedPothole
from app.schemas.pipeline import PipelineDetectionItem, PipelineProcessResponse
from app.services.association import (
    AssociationService,
    get_association_service,
)
from app.services.detector import (
    DetectorAuthError,
    DetectorInvalidInputError,
    DetectorServiceError,
    DetectorUnavailableError,
    PotholeDetectorService,
    get_detector_service,
)
from app.services.storage import (
    InvalidImageError,
    StorageConfigurationError,
    StorageServiceError,
    StorageUploadError,
    SupabaseStorageService,
    get_storage_service,
    validate_image_file,
)

logger = logging.getLogger(__name__)


class PipelineServiceError(Exception):
    """Base exception for pipeline service errors."""
    pass


class PipelineService:
    """
    Deterministic orchestration service coordinating:
    1. Image validation & inference via YOLO detector
    2. Zero-detection handling
    3. Crop generation via Pillow
    4. Object storage persistence for original image & crops
    5. Report creation in PostgreSQL/PostGIS
    6. Candidate evaluation & duplicate association
    """

    def __init__(
        self,
        detector_service: PotholeDetectorService | None = None,
        storage_service: SupabaseStorageService | None = None,
        association_service: AssociationService | None = None,
    ):
        self.detector_service = detector_service or get_detector_service()
        self.storage_service = storage_service or get_storage_service()
        self.association_service = association_service or get_association_service()

    def generate_crop(
        self,
        image_bytes: bytes,
        box: BoxXYXY,
        orig_ext: str,
    ) -> bytes:
        """
        Extracts a cropped image from raw image bytes using detection corner coordinates.
        Clamps coordinates to image boundaries and handles alpha channel conversion for JPEG.
        """
        with Image.open(io.BytesIO(image_bytes)) as img:
            img_w, img_h = img.size
            x1 = max(0, min(img_w, int(round(box.x1))))
            y1 = max(0, min(img_h, int(round(box.y1))))
            x2 = max(0, min(img_w, int(round(box.x2))))
            y2 = max(0, min(img_h, int(round(box.y2))))

            # Fallback to full image if box has non-positive area
            if x2 <= x1 or y2 <= y1:
                x1, y1, x2, y2 = 0, 0, img_w, img_h

            cropped = img.crop((x1, y1, x2, y2))

            fmt = "JPEG"
            if orig_ext.lower() in (".png", "image/png"):
                fmt = "PNG"
            elif orig_ext.lower() in (".webp", "image/webp"):
                fmt = "WEBP"

            if fmt == "JPEG" and cropped.mode in ("RGBA", "P", "LA"):
                cropped = cropped.convert("RGB")

            out_buf = io.BytesIO()
            cropped.save(out_buf, format=fmt)
            return out_buf.getvalue()

    def process_image(
        self,
        db: Session,
        image_bytes: bytes,
        filename: str,
        latitude: float,
        longitude: float,
        observed_at: datetime | None = None,
        heading_degrees: float | None = None,
        user_id: uuid.UUID | None = None,
    ) -> PipelineProcessResponse:
        """
        Orchestrates full processing pipeline for a single uploaded road image.
        """
        # 1. Image validation
        orig_mime, orig_ext = validate_image_file(image_bytes, field_name="image")

        # 2. Timezone-aware timestamp check
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)
        elif observed_at.tzinfo is None or observed_at.tzinfo.utcoffset(observed_at) is None:
            raise PipelineServiceError("observed_at must be timezone-aware.")

        # 3. Model inference via detector service
        detection_response = self.detector_service.detect_from_bytes(
            image_bytes=image_bytes,
            filename=filename,
            mime_type=orig_mime,
        )

        detections = detection_response.detections
        detections_count = len(detections)

        # 4. Zero detections handling
        if detections_count == 0:
            return PipelineProcessResponse(
                status="no_detections",
                detections_count=0,
                reports_created_count=0,
                results=[],
                errors=[],
            )

        # 5. Upload original image once to private storage
        primary_id = uuid.uuid4()
        orig_path = f"reports/{primary_id}/original{orig_ext}"
        self.storage_service.upload_file(
            object_path=orig_path,
            data=image_bytes,
            content_type=orig_mime,
            upsert=True,
        )

        results: list[PipelineDetectionItem] = []
        errors: list[str] = []
        reports_created_count = 0

        # 6. Process each detected pothole
        for idx, det in enumerate(detections):
            report_id = primary_id if idx == 0 else uuid.uuid4()
            crop_path: str | None = None
            try:
                # 6a. Generate cropped image bytes
                crop_bytes = self.generate_crop(image_bytes, det.box_xyxy, orig_ext)
                crop_mime, crop_ext = validate_image_file(crop_bytes, field_name="cropped_image")

                # 6b. Upload crop to private storage
                crop_path = f"reports/{report_id}/cropped{crop_ext}"
                self.storage_service.upload_file(
                    object_path=crop_path,
                    data=crop_bytes,
                    content_type=crop_mime,
                    upsert=True,
                )

                # 6c. Create and commit report
                loc = WKTElement(f"POINT({longitude} {latitude})", srid=4326)
                report = Report(
                    id=report_id,
                    pothole_id=None,
                    user_id=user_id,
                    source_image_id=primary_id,
                    detection_index=idx,
                    observed_at=observed_at,
                    location=loc,
                    heading_degrees=heading_degrees,
                    detection_confidence=det.confidence,
                    bounding_box={
                        "x": det.bounding_box.x,
                        "y": det.bounding_box.y,
                        "width": det.bounding_box.width,
                        "height": det.bounding_box.height,
                    },
                    image_url=orig_path,
                    crop_url=crop_path,
                    model_version=detection_response.model_version,
                )
                db.add(report)
                db.commit()
                db.refresh(report)
                reports_created_count += 1

                # 6d. Run duplicate association for newly created report
                association_result = None
                assoc_error: str | None = None
                try:
                    association_result = self.association_service.evaluate_and_associate(
                        db=db,
                        report_id=report.id,
                    )
                except Exception as assoc_exc:
                    logger.warning(
                        f"Association evaluation failed for report '{report.id}': {assoc_exc}"
                    )
                    assoc_error = f"Association failed: {assoc_exc}"

                results.append(
                    PipelineDetectionItem(
                        detection_index=idx,
                        confidence=det.confidence,
                        bounding_box=det.bounding_box,
                        report_id=report.id,
                        image_url=orig_path,
                        crop_url=crop_path,
                        association=association_result,
                        error=assoc_error,
                    )
                )
                if assoc_error:
                    errors.append(f"Detection {idx}: {assoc_error}")

            except Exception as det_exc:
                db.rollback()
                if crop_path:
                    self.storage_service.clean_up_files([crop_path])
                err_msg = f"Detection {idx} failed: {det_exc}"
                logger.error(err_msg)
                errors.append(err_msg)
                results.append(
                    PipelineDetectionItem(
                        detection_index=idx,
                        confidence=det.confidence,
                        bounding_box=det.bounding_box,
                        report_id=None,
                        image_url=orig_path,
                        crop_url=None,
                        association=None,
                        error=str(det_exc),
                    )
                )

        # 7. Determine overall pipeline outcome status
        if reports_created_count == detections_count and not errors:
            status = "success"
        elif reports_created_count > 0:
            status = "partial_success"
        else:
            status = "failed"

        return PipelineProcessResponse(
            status=status,
            detections_count=detections_count,
            reports_created_count=reports_created_count,
            results=results,
            errors=errors,
        )

    def process_image_events(
        self,
        db: Session,
        image_bytes: bytes,
        filename: str,
        latitude: float,
        longitude: float,
        observed_at: datetime | None = None,
        heading_degrees: float | None = None,
        user_id: uuid.UUID | None = None,
    ) -> Iterator[dict[str, Any]]:
        """
        Yields real-time NDJSON event dictionaries corresponding to each execution milestone.
        """
        yield {
            "type": "stage",
            "stage": "pipeline",
            "status": "started",
            "message": "Pipeline processing started",
        }

        # Stage 1: Validation
        yield {
            "type": "stage",
            "stage": "validation",
            "status": "started",
            "message": "Validating image format and coordinates",
        }
        try:
            orig_mime, orig_ext = validate_image_file(image_bytes, field_name="image")
            if observed_at is None:
                observed_at = datetime.now(timezone.utc)
            elif observed_at.tzinfo is None or observed_at.tzinfo.utcoffset(observed_at) is None:
                raise PipelineServiceError("observed_at must be timezone-aware.")
        except Exception as val_exc:
            err_msg = str(val_exc)
            yield {
                "type": "error",
                "stage": "validation",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted due to validation failure: {err_msg}",
            }
            return

        yield {
            "type": "stage",
            "stage": "validation",
            "status": "completed",
            "message": "Image and parameters validated successfully",
        }

        # Stage 2: Detection
        yield {
            "type": "stage",
            "stage": "detection",
            "status": "started",
            "message": "Running pothole detection inference",
        }
        try:
            detection_response = self.detector_service.detect_from_bytes(
                image_bytes=image_bytes,
                filename=filename,
                mime_type=orig_mime,
            )
        except DetectorUnavailableError:
            err_msg = "Pothole detection service is temporarily unavailable."
            yield {
                "type": "error",
                "stage": "detection",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return
        except DetectorAuthError:
            err_msg = "Detector service authentication failed."
            yield {
                "type": "error",
                "stage": "detection",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return
        except Exception as det_exc:
            err_msg = f"Detection failed: {det_exc}"
            yield {
                "type": "error",
                "stage": "detection",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return

        detections = detection_response.detections
        detections_count = len(detections)

        yield {
            "type": "stage",
            "stage": "detection",
            "status": "completed",
            "message": f"Detection completed: {detections_count} pothole(s) found",
            "progress": {"detections_count": detections_count},
            "data": {
                "detections_count": detections_count,
                "detections": [
                    {
                        "detection_index": idx,
                        "class_name": det.class_name,
                        "confidence": det.confidence,
                        "bounding_box": det.bounding_box.model_dump(mode="json"),
                        "box_xyxy": det.box_xyxy.model_dump(mode="json"),
                    }
                    for idx, det in enumerate(detections)
                ],
                "image_shape": detection_response.image_shape,
            },
        }

        # Zero detection check
        if detections_count == 0:
            zero_response = PipelineProcessResponse(
                status="no_detections",
                detections_count=0,
                reports_created_count=0,
                results=[],
                errors=[],
            )
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "completed",
                "message": "Pipeline completed: 0 potholes detected",
                "data": {"result": zero_response.model_dump(mode="json")},
            }
            return

        # Stage 3: Storage upload of original image
        primary_id = uuid.uuid4()
        orig_path = f"reports/{primary_id}/original{orig_ext}"
        yield {
            "type": "stage",
            "stage": "storage_original",
            "status": "started",
            "message": "Uploading original observation image to storage",
        }
        try:
            self.storage_service.upload_file(
                object_path=orig_path,
                data=image_bytes,
                content_type=orig_mime,
                upsert=True,
            )
        except StorageUploadError:
            err_msg = "Failed to upload original image to storage service."
            yield {
                "type": "error",
                "stage": "storage_original",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return
        except StorageConfigurationError:
            err_msg = "Storage service is not configured properly."
            yield {
                "type": "error",
                "stage": "storage_original",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return
        except Exception as stor_exc:
            err_msg = f"Storage upload failed: {stor_exc}"
            yield {
                "type": "error",
                "stage": "storage_original",
                "status": "failed",
                "message": err_msg,
            }
            yield {
                "type": "stage",
                "stage": "pipeline",
                "status": "failed",
                "message": f"Pipeline aborted: {err_msg}",
            }
            return

        yield {
            "type": "stage",
            "stage": "storage_original",
            "status": "completed",
            "message": "Original observation image uploaded to storage",
            "data": {"image_url": orig_path},
        }

        results: list[PipelineDetectionItem] = []
        errors: list[str] = []
        reports_created_count = 0

        # Per-detection processing
        for idx, det in enumerate(detections):
            report_id = primary_id if idx == 0 else uuid.uuid4()
            crop_path: str | None = None
            det_num = idx + 1

            # Crop generation
            yield {
                "type": "stage",
                "stage": "crop_generation",
                "status": "started",
                "message": f"Generating crop for detection {det_num}/{detections_count}",
                "progress": {"detection_index": idx, "total": detections_count},
            }
            try:
                crop_bytes = self.generate_crop(image_bytes, det.box_xyxy, orig_ext)
                crop_mime, crop_ext = validate_image_file(crop_bytes, field_name="cropped_image")
                yield {
                    "type": "stage",
                    "stage": "crop_generation",
                    "status": "completed",
                    "message": f"Crop generated for detection {det_num}/{detections_count}",
                    "progress": {"detection_index": idx, "total": detections_count},
                }
            except Exception as crop_exc:
                err_msg = f"Crop generation failed for detection {det_num}: {crop_exc}"
                errors.append(err_msg)
                yield {
                    "type": "error",
                    "stage": "crop_generation",
                    "status": "failed",
                    "message": err_msg,
                    "progress": {"detection_index": idx, "total": detections_count},
                }
                results.append(
                    PipelineDetectionItem(
                        detection_index=idx,
                        confidence=det.confidence,
                        bounding_box=det.bounding_box,
                        report_id=None,
                        image_url=orig_path,
                        crop_url=None,
                        association=None,
                        error=str(crop_exc),
                    )
                )
                continue

            # Crop upload
            crop_path = f"reports/{report_id}/cropped{crop_ext}"
            yield {
                "type": "stage",
                "stage": "crop_upload",
                "status": "started",
                "message": f"Uploading crop {det_num}/{detections_count} to storage",
                "progress": {"detection_index": idx, "total": detections_count},
            }
            try:
                self.storage_service.upload_file(
                    object_path=crop_path,
                    data=crop_bytes,
                    content_type=crop_mime,
                    upsert=True,
                )
                yield {
                    "type": "stage",
                    "stage": "crop_upload",
                    "status": "completed",
                    "message": f"Crop {det_num}/{detections_count} uploaded to storage",
                    "progress": {"detection_index": idx, "total": detections_count},
                    "data": {"crop_url": crop_path},
                }
            except Exception as crop_up_exc:
                err_msg = f"Crop upload failed for detection {det_num}: {crop_up_exc}"
                errors.append(err_msg)
                yield {
                    "type": "error",
                    "stage": "crop_upload",
                    "status": "failed",
                    "message": err_msg,
                    "progress": {"detection_index": idx, "total": detections_count},
                }
                results.append(
                    PipelineDetectionItem(
                        detection_index=idx,
                        confidence=det.confidence,
                        bounding_box=det.bounding_box,
                        report_id=None,
                        image_url=orig_path,
                        crop_url=None,
                        association=None,
                        error=str(crop_up_exc),
                    )
                )
                continue

            # Report creation
            yield {
                "type": "stage",
                "stage": "report_creation",
                "status": "started",
                "message": f"Creating report record for detection {det_num}/{detections_count}",
                "progress": {"detection_index": idx, "total": detections_count},
            }
            try:
                loc = WKTElement(f"POINT({longitude} {latitude})", srid=4326)
                report = Report(
                    id=report_id,
                    pothole_id=None,
                    user_id=user_id,
                    source_image_id=primary_id,
                    detection_index=idx,
                    observed_at=observed_at,
                    location=loc,
                    heading_degrees=heading_degrees,
                    detection_confidence=det.confidence,
                    bounding_box={
                        "x": det.bounding_box.x,
                        "y": det.bounding_box.y,
                        "width": det.bounding_box.width,
                        "height": det.bounding_box.height,
                    },
                    image_url=orig_path,
                    crop_url=crop_path,
                    model_version=detection_response.model_version,
                )
                db.add(report)
                db.commit()
                db.refresh(report)
                reports_created_count += 1
                yield {
                    "type": "stage",
                    "stage": "report_creation",
                    "status": "completed",
                    "message": f"Report created for detection {det_num}/{detections_count}",
                    "progress": {"detection_index": idx, "total": detections_count},
                    "data": {"report_id": str(report.id)},
                }
            except Exception as rep_exc:
                db.rollback()
                if crop_path:
                    self.storage_service.clean_up_files([crop_path])
                err_msg = f"Report creation failed for detection {det_num}: {rep_exc}"
                errors.append(err_msg)
                yield {
                    "type": "error",
                    "stage": "report_creation",
                    "status": "failed",
                    "message": err_msg,
                    "progress": {"detection_index": idx, "total": detections_count},
                }
                results.append(
                    PipelineDetectionItem(
                        detection_index=idx,
                        confidence=det.confidence,
                        bounding_box=det.bounding_box,
                        report_id=None,
                        image_url=orig_path,
                        crop_url=None,
                        association=None,
                        error=str(rep_exc),
                    )
                )
                continue

            # Association evaluation
            yield {
                "type": "stage",
                "stage": "association",
                "status": "started",
                "message": f"Evaluating duplicate associations for detection {det_num}/{detections_count}",
                "progress": {"detection_index": idx, "total": detections_count},
            }
            association_result = None
            assoc_error: str | None = None
            try:
                association_result = self.association_service.evaluate_and_associate(
                    db=db,
                    report_id=report.id,
                )
                qual_count = association_result.qualifying_candidates_count
                yield {
                    "type": "stage",
                    "stage": "association",
                    "status": "completed",
                    "message": f"Association completed for detection {det_num}/{detections_count}: {qual_count} qualifying candidate(s)",
                    "progress": {"detection_index": idx, "total": detections_count},
                    "data": {"qualifying_candidates_count": qual_count},
                }
            except Exception as assoc_exc:
                assoc_error = f"Association failed: {assoc_exc}"
                errors.append(f"Detection {idx}: {assoc_error}")
                yield {
                    "type": "error",
                    "stage": "association",
                    "status": "failed",
                    "message": assoc_error,
                    "progress": {"detection_index": idx, "total": detections_count},
                }

            results.append(
                PipelineDetectionItem(
                    detection_index=idx,
                    confidence=det.confidence,
                    bounding_box=det.bounding_box,
                    report_id=report.id,
                    image_url=orig_path,
                    crop_url=crop_path,
                    association=association_result,
                    error=assoc_error,
                )
            )

        # Final status calculation
        if reports_created_count == detections_count and not errors:
            final_status = "success"
        elif reports_created_count > 0:
            final_status = "partial_success"
        else:
            final_status = "failed"

        final_response = PipelineProcessResponse(
            status=final_status,
            detections_count=detections_count,
            reports_created_count=reports_created_count,
            results=results,
            errors=errors,
        )

        yield {
            "type": "stage",
            "stage": "pipeline",
            "status": "completed",
            "message": f"Pipeline execution completed with status '{final_status}'",
            "data": {"result": final_response.model_dump(mode="json")},
        }


def get_pipeline_service(
    detector_service: PotholeDetectorService = Depends(get_detector_service),
    storage_service: SupabaseStorageService = Depends(get_storage_service),
    association_service: AssociationService = Depends(get_association_service),
) -> PipelineService:
    """FastAPI dependency provider for PipelineService."""
    return PipelineService(
        detector_service=detector_service,
        storage_service=storage_service,
        association_service=association_service,
    )
