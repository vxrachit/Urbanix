# Urbanix Backend

FastAPI backend service and database layer for the Urbanix pothole detection and association system.

---

## 1. Prerequisites and Python Version

- **Python**: Python 3.11+ (verified up to Python 3.14).
- **Database**: Supabase PostgreSQL 17 with the **PostGIS** extension (verified version 3.3.7) enabled.

---

## 2. Setup and Virtual Environment (Windows PowerShell)

Open PowerShell and navigate to the `backend/` directory:

```powershell
cd backend

# Create a virtual environment (if not already created)
python -m venv .venv

# Activate the virtual environment
.\.venv\Scripts\Activate.ps1
```

> **Note**: If script execution is restricted on Windows, run:
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

---

## 3. Install Dependencies

With the virtual environment activated, install the required packages:

```powershell
pip install -r requirements.txt
```

Key packages installed:
- `fastapi` & `uvicorn[standard]` — Web API framework and ASGI server.
- `SQLAlchemy>=2.0.0` — Declarative 2.x ORM models and connection pooling.
- `alembic>=1.13.0` — Database schema migration tool.
- `psycopg[binary]>=3.1.0` — Modern PostgreSQL driver for Python.
- `geoalchemy2>=0.14.0` — PostGIS geography and geometry spatial types.
- `pytest` & `httpx` — Test suite and test client.
- `Pillow>=10.0.0` — Image processing for perceptual hashing and crop validation.

---

## 4. Environment Configuration

Copy the example environment configuration file:

```powershell
cp .env.example .env
```

Edit `.env` and configure `DATABASE_URL`:

```env
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE
```

> ⚠️ **CRITICAL SECURITY WARNING**:
> - Never commit `.env` or any file containing real database credentials to Git.
> - Ensure `.env` is listed in your root `.gitignore`.

---

## 5. Supabase Connection String and Driver Format

1. Go to your **Supabase Dashboard** > **Project Settings** > **Database**.
2. Under **Connection string**, select **URI** (Direct connection or Session/Transaction pooler).
3. Supabase URIs typically begin with `postgresql://...` or `postgres://...`.
4. **Driver Scheme Requirement**:
   For SQLAlchemy using psycopg v3, the connection string scheme must be:
   ```text
   postgresql+psycopg://postgres.[project-ref]:[YOUR-PASSWORD]@[host]:[port]/postgres
   ```
   *Note: Urbanix's settings module automatically normalizes standard `postgresql://` or `postgres://` URLs to `postgresql+psycopg://` if provided without the driver specifier.*
5. **Special Characters in Passwords**:
   If your database password contains characters like `@`, `:`, `/`, or `%`, ensure they are URL-encoded (e.g., using `urllib.parse.quote_plus`).

---

## 6. Database Schema & Migrations

The database layer defines three core tables:

1. **`potholes`**: Physical real-world potholes.
   - `id`: UUID primary key.
   - `location`: PostGIS `geography(POINT, 4326)` with a GiST spatial index.
   - `status`: Status string (default `"active"`).
   - `created_at`, `updated_at`: Timezone-aware timestamps (`TIMESTAMP WITH TIME ZONE`).

2. **`reports`**: Individual observation/detection submissions.
   - `id`: UUID primary key.
   - `pothole_id`: Nullable foreign key (`REFERENCES potholes(id) ON DELETE SET NULL`).
   - `observed_at`: Timezone-aware timestamp.
   - `location`: PostGIS `geography(POINT, 4326)` (nullable to allow submission without immediate GPS fix).
   - `heading_degrees`: Float camera heading in degrees [0, 360].
   - `detection_confidence`: Float detection confidence score [0.0, 1.0].
   - `bounding_box`: JSONB bounding box metadata.
   - `image_url` & `crop_url`: Object-storage paths/URLs (raw binary images are not stored in PostgreSQL).
   - `model_version`: Detection model version string.
   - `created_at`: Timezone-aware timestamp.
   - *Indexes*: GiST spatial index on `location`, index on `pothole_id`, index on `observed_at`, and composite index on `(pothole_id, observed_at)`.

3. **`associations`**: Pairwise candidate comparisons for duplicate association.
   - `id`: UUID primary key.
   - `report_a_id`, `report_b_id`: Foreign keys (`REFERENCES reports(id) ON DELETE CASCADE`).
   - `gps_distance_m`, `time_delta_seconds`, `heading_delta_degrees`, `visual_similarity`.
   - `decision`: String (e.g., `'same'`, `'different'`, `'uncertain'`).
   - `classifier_version`: Model/classifier version string.
   - `created_at`: Timezone-aware timestamp.
   - *Integrity Constraints*:
     - Canonical ordering: `CHECK (report_a_id < report_b_id)`. This prevents self-pairing (`A != A`) and ensures that unordered pairs `{A, B}` are always represented in one canonical order.
     - Uniqueness: `UNIQUE (report_a_id, report_b_id)`. Combined with the canonical order check, symmetric duplicates `(B, A)` cannot be inserted.

### Generating and Applying Migrations

> ⚠️ **IMPORTANT**:
> Migrations alter the remote database. **Do not run `alembic upgrade head` against the real Supabase project without explicit team approval.** On this branch, migrations are verified locally and offline.

To inspect the raw SQL that would be generated without connecting to a live database:

```powershell
alembic upgrade head --sql
```

When authorized to apply migrations to your target database:

```powershell
# Generate a new migration (requires live database connection for autogeneration diff)
alembic revision --autogenerate -m "initial database schema"

# Review the migration script in alembic/versions/

# Apply pending migrations to the database
alembic upgrade head
```

---

## 7. Running Tests

Run the full offline test suite without live database credentials:

```powershell
pytest
```

Run with detailed verbose output:

```powershell
pytest -v
```

### Optional Live Database Integration Tests

To optionally run integration tests against a live Supabase instance with PostGIS enabled:

```powershell
$env:DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE"
$env:RUN_INTEGRATION_TESTS="1"
pytest tests/test_db_integration.py
```

To run the live report API smoke test:

```powershell
$env:RUN_LIVE_API_TEST="1"
pytest tests/test_reports_api.py -k test_live_supabase_report_creation_smoke
pytest tests/test_nearby_reports_api.py -k test_nearby_reports_live_supabase_integration
```

---

## 8. Running the Development Server and Interactive Docs

Start the FastAPI application locally:

```powershell
uvicorn app.main:app --reload
```

- **Health check**: `http://localhost:8000/health` (no database connection required).
- **Interactive OpenAPI documentation (Swagger UI)**: `http://localhost:8000/docs`
- **ReDoc documentation**: `http://localhost:8000/redoc`

---

## 9. Report Creation API (`POST /api/v1/reports`)

Creates an observation report in the `reports` table.

> **Note on Architecture**:
> A report represents an individual detection observation, not necessarily a new physical pothole. Physical pothole association is handled downstream; this endpoint creates the observation record without assigning a `pothole_id` or creating physical `potholes` records.

### Endpoint Details
- **Method**: `POST`
- **Path**: `/api/v1/reports`
- **Content-Type**: `application/json`

### Request Fields

| Field | Type | Required | Description / Constraints |
| :--- | :--- | :--- | :--- |
| `observed_at` | string (ISO-8601) | **Yes** | Timezone-aware timestamp (e.g. `2026-10-11T12:00:00Z` or `2026-10-11T17:30:00+05:30`). Naive timestamps without an offset are rejected. |
| `latitude` | float | Optional | WGS 84 latitude in `[-90.0, 90.0]`. Must be supplied together with `longitude`. |
| `longitude` | float | Optional | WGS 84 longitude in `[-180.0, 180.0]`. Must be supplied together with `latitude`. |
| `heading_degrees` | float | Optional | Camera / vehicle heading in `[0.0, 360.0]`. |
| `detection_confidence` | float | Optional | Detector confidence score in `[0.0, 1.0]`. |
| `bounding_box` | object | Optional | Bounding box coordinates/metadata (e.g. `{"x": 100, "y": 150, "width": 80, "height": 60}`). |
| `image_url` | string | Optional | Storage path/URL (max 2048 chars). *File uploads are out of scope; binary images are never stored in PostgreSQL.* |
| `crop_url` | string | Optional | Storage path/URL for cropped pothole (max 2048 chars). |
| `model_version` | string | Optional | Detection model identifier (max 100 chars). |

> ⚠️ **PostGIS Coordinate Ordering**:
> PostGIS `geography(POINT, 4326)` stores coordinates in **longitude first, latitude second** order: `POINT(longitude latitude)`. When converting from client input, Urbanix strictly maps `(longitude, latitude)`.

### Example Request

```json
{
  "observed_at": "2026-10-11T12:00:00Z",
  "latitude": 28.7041,
  "longitude": 77.1025,
  "heading_degrees": 180.5,
  "detection_confidence": 0.92,
  "bounding_box": {
    "x": 100,
    "y": 150,
    "width": 80,
    "height": 60
  },
  "image_url": "reports/2026/10/11/img_001.jpg",
  "crop_url": "crops/2026/10/11/crop_001.jpg",
  "model_version": "yolo-v11x-pothole-v1"
}
```

### Example Response (`201 Created`)

```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "pothole_id": null,
  "observed_at": "2026-10-11T12:00:00Z",
  "latitude": 28.7041,
  "longitude": 77.1025,
  "heading_degrees": 180.5,
  "detection_confidence": 0.92,
  "bounding_box": {
    "x": 100,
    "y": 150,
    "width": 80,
    "height": 60
  },
  "image_url": "reports/2026/10/11/img_001.jpg",
  "crop_url": "crops/2026/10/11/crop_001.jpg",
  "model_version": "yolo-v11x-pothole-v1",
  "created_at": "2026-10-11T12:00:05.123456Z"
}
```

### Error Responses
- **`422 Unprocessable Entity`**: Returned on validation failures (e.g., naive timestamp, latitude without longitude, out-of-range values, or client-supplied extra fields like `id` or `pothole_id`).
- **`500 Internal Server Error`**: Generic error message returned on database or server failures. Database exceptions and connection strings are masked and never exposed to the client.

---

## 10. Nearby Report Candidate Search API (`GET /api/v1/reports/nearby`)

Searches for existing pothole observation reports within a specified geographic radius (in metres) of given GPS coordinates.

> **Note on Candidate Generation**:
> This endpoint generates candidate matches for future duplicate association. It does not automatically classify reports as duplicates or create/merge physical pothole entities.

### Endpoint Details
- **Method**: `GET`
- **Path**: `/api/v1/reports/nearby`
- **Response Format**: `application/json`

### Query Parameters

| Parameter | Type | Required | Default | Constraints / Description |
| :--- | :--- | :--- | :--- | :--- |
| `latitude` | float | **Yes** | - | Center point latitude in `[-90.0, 90.0]`. |
| `longitude` | float | **Yes** | - | Center point longitude in `[-180.0, 180.0]`. |
| `radius_meters` | float | No | `50.0` | Search radius in metres (`gt=0`, `le=5000.0`). |
| `exclude_report_id` | UUID | No | `null` | Optional report ID to exclude from candidate results (e.g., the current report being compared). |
| `limit` | integer | No | `20` | Maximum candidate results to return (`gt=0`, `le=100`). |

### Spatial Search Implementation
- Point construction: **longitude first, latitude second** in PostGIS with SRID 4326 (`ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)`).
- Filter: Uses PostGIS `ST_DWithin` on the `geography` type, which measures geodesic distance in metres on the WGS 84 ellipsoid and leverages the GiST spatial index `idx_reports_location`.
- Results order: Ascending order of calculated distance (`ST_Distance`), returning the closest candidate reports first.
- Coordinates in results: Extracted from PostGIS geography via `ST_Y` (latitude) and `ST_X` (longitude) rather than raw hexadecimal representations.
- Distance format: Measured in metres, rounded to 2 decimal places.

### Example Request

```http
GET /api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&radius_meters=50&limit=20 HTTP/1.1
Host: localhost:8000
```

### Example Response (`200 OK`)

```json
{
  "count": 1,
  "results": [
    {
      "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "pothole_id": null,
      "observed_at": "2026-10-11T12:00:00Z",
      "latitude": 28.7041,
      "longitude": 77.1025,
      "distance_meters": 0.0,
      "heading_degrees": 180.5,
      "detection_confidence": 0.92,
      "bounding_box": {
        "x": 100,
        "y": 150,
        "width": 80,
        "height": 60
      },
      "image_url": "reports/2026/10/11/img_001.jpg",
      "crop_url": "crops/2026/10/11/crop_001.jpg",
      "model_version": "yolo-v11x-pothole-v1",
      "created_at": "2026-10-11T12:00:05.123456Z"
    }
  ]
}
```

When no matching reports are within the radius, the endpoint returns:
```json
{
  "count": 0,
  "results": []
}
```

---

## 11. Report Association Pipeline V1 (`POST /api/v1/reports/{report_id}/associate`)

Evaluates whether a source report and nearby observation reports represent duplicate sightings of the same physical pothole using spatial distance and observation time proximity.

> **Scope Note**:
> Pipeline V1 uses a heuristic spatial-temporal scoring algorithm. Heading and visual embedding similarity (YOLO feature embeddings) are reserved for future pipeline iterations. Association is invoked on-demand via this endpoint and is not automatically triggered during report creation.

### Endpoint Details
- **Method**: `POST`
- **Path**: `/api/v1/reports/{report_id}/associate`
- **Response Format**: `application/json`

### Path Parameters
- `report_id` (UUID, required): The UUID of the source report to evaluate.

### Configuration Parameters (Defaults)
Configured via environment variables (with safe fallbacks):
- `ASSOCIATION_MAX_DISTANCE_METERS`: Maximum distance threshold (`50.0` metres).
- `ASSOCIATION_MAX_TIME_DELTA_SECONDS`: Maximum observation time difference (`86400.0` seconds / 24 hours).
- `ASSOCIATION_MAX_CANDIDATES`: Maximum candidate reports evaluated (`20`).
- `ASSOCIATION_DISTANCE_WEIGHT`: Weight for distance score (`0.7`).
- `ASSOCIATION_TIME_WEIGHT`: Weight for time score (`0.3`).
- `ASSOCIATION_DECISION_THRESHOLD`: Threshold to qualify for association (`0.75`).
- `ASSOCIATION_CLASSIFIER_VERSION`: Version identifier persisted to database (`v1-heuristic`).

### Scoring Algorithm
1. **Distance Score ($S_{\text{dist}}$)**:
   Decreases linearly from $1.0$ at $0\text{ m}$ to $0.0$ at the maximum configured distance ($50\text{ m}$):
   $$S_{\text{dist}} = \max\left(0.0, \min\left(1.0, 1.0 - \frac{d}{d_{\max}}\right)\right)$$
2. **Time Score ($S_{\text{time}}$)**:
   Decreases linearly from $1.0$ at $0\text{ s}$ difference to $0.0$ at the maximum configured time delta ($24\text{ h}$):
   $$S_{\text{time}} = \max\left(0.0, \min\left(1.0, 1.0 - \frac{\Delta t}{\Delta t_{\max}}\right)\right)$$
3. **Combined Association Score ($S$)**:
   Weighted linear combination bounded in $[0.0, 1.0]$:
   $$S = 0.7 \cdot S_{\text{dist}} + 0.3 \cdot S_{\text{time}}$$
4. **Qualification & Decision**:
   - If $S \ge 0.75$: `qualifies = true`, `decision = "same"`. Persisted to the `associations` table.
   - If $S < 0.75$: `qualifies = false`, `decision = "different"`. Not persisted to database.

### Deduplication and Persistence Strategy
- **Canonical UUID Ordering**: Enforces `report_a_id < report_b_id` on all stored pairs, satisfying the schema check constraint `check_association_ordered_reports` and preventing duplicate inverse entries `(B, A)`.
- **Self-Association Prevention**: Cannot pair a report with itself (`report_a_id != report_b_id`).
- **Idempotent Repeated Calls**: Existing association records are checked before insertion; already associated pairs receive `persistence_status = "already_exists"` without triggering unique constraint violations or duplicate rows.

### Example Request

```http
POST /api/v1/reports/3fa85f64-5717-4562-b3fc-2c963f66afa6/associate HTTP/1.1
Host: localhost:8000
```

### Example Response (`200 OK`)

```json
{
  "source_report_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "evaluated_candidates_count": 1,
  "qualifying_candidates_count": 1,
  "candidates": [
    {
      "candidate_report_id": "11111111-2222-3333-4444-555555555555",
      "distance_meters": 10.0,
      "time_delta_seconds": 3600.0,
      "distance_score": 0.8,
      "time_score": 0.9583,
      "association_score": 0.8475,
      "qualifies": true,
      "decision": "same",
      "persistence_status": "persisted",
      "association_id": "8bb96ca6-4d26-4d43-a612-ef681b3ce9d0"
    }
  ]
}
```

### Error Responses
- **`400 Bad Request`**: Returned if the source report does not have GPS coordinates or has invalid coordinates.
- **`404 Not Found`**: Returned if the source report ID does not exist.
- **`422 Unprocessable Entity`**: Returned if the path parameter is not a valid UUID.
- **`500 Internal Server Error`**: Returned if a database or configuration error occurs. Connection details and credentials are masked.

---

## 12. Pothole Detection API (`POST /api/v1/detect/*`)

Integrates with the dedicated Ultralytics Platform hosted YOLOv8s inference model:
- **Deployment**: `urbanix-yolov8s`
- **Location**: Cloud serving region (`Delhi, India`)
- **Task**: Object detection for `pothole` class
- **Output**: Formatted directly into Urbanix Report-compatible bounding box payloads (`{"x": ..., "y": ..., "width": ..., "height": ...}`)

### Environment Configuration

Configure in `.env`:
```env
ULTRALYTICS_API_KEY=your-api-key
ULTRALYTICS_API_URL=https://your-model-url
ULTRALYTICS_CONFIDENCE_THRESHOLD=0.25
ULTRALYTICS_IOU_THRESHOLD=0.7
ULTRALYTICS_IMAGE_SIZE=640
ULTRALYTICS_MODEL_VERSION=urbanix-yolov8s
```

### Endpoints

#### 1. Deployment Health (`GET /api/v1/detect/health`)
Checks deployment health, model ID, and hosting region.

**Example Response**:
```json
{
  "status": "healthy",
  "deployment": "urbanix-yolov8s",
  "model_id": "6ac4f24528e15067fb4f02f7",
  "location": "Delhi, India",
  "endpoint_url": "https://predict-6ac4f296d0c684f16582c51f-dproatj77a-em.a.run.app/predict"
}
```

#### 2. Detect from Image File Upload (`POST /api/v1/detect/image`)
- **Content-Type**: `multipart/form-data`
- **Parameters**:
  - `file`: Image file (JPEG, PNG, WEBP)
  - `conf` (optional query float): Confidence threshold override `[0.01, 1.0]`
  - `iou` (optional query float): IoU NMS threshold override `[0.0, 0.95]`
  - `imgsz` (optional query int): Inference size override `[32, 1280]`

#### 3. Detect from Remote Image URL (`POST /api/v1/detect/url`)
- **Content-Type**: `application/json`
- **Body**:
  ```json
  {
    "image_url": "https://example.com/road_image.jpg",
    "confidence_threshold": 0.25,
    "iou_threshold": 0.7
  }
  ```

#### Example Detection Response (`200 OK`)
```json
{
  "potholes_count": 1,
  "detections": [
    {
      "class_name": "pothole",
      "class_id": 0,
      "confidence": 0.9123,
      "bounding_box": {
        "x": 120.0,
        "y": 200.0,
        "width": 140.0,
        "height": 110.0
      },
      "box_xyxy": {
        "x1": 120.0,
        "y1": 200.0,
        "x2": 260.0,
        "y2": 310.0
      }
    }
  ],
  "model_version": "urbanix-yolov8s",
  "image_shape": [1080, 810],
  "speed": {
    "preprocess_ms": 2.2,
    "inference_ms": 180.5,
    "postprocess_ms": 1.0,
    "total_ms": 183.7
  },
  "top_detection": {
    "class_name": "pothole",
    "class_id": 0,
    "confidence": 0.9123,
    "bounding_box": {
      "x": 120.0,
      "y": 200.0,
      "width": 140.0,
      "height": 110.0
    },
    "box_xyxy": {
      "x1": 120.0,
      "y1": 200.0,
      "x2": 260.0,
      "y2": 310.0
    }
  }
}
```

---

## 13. Image Storage API (`POST /api/v1/reports/{report_id}/images`)

Uploads observation images to the private Supabase Storage bucket `pothole-images` and updates the report record with predictable storage object paths.

> **Privacy & Storage Model**:
> Storage object paths (e.g. `reports/<report_id>/original.jpg` and `reports/<report_id>/cropped.png`) are stored in `image_url` and `crop_url`. The storage bucket remains private; raw image bytes and permanent public URLs are never stored in PostgreSQL.

### Endpoint Details
- **Method**: `POST`
- **Path**: `/api/v1/reports/{report_id}/images`
- **Content-Type**: `multipart/form-data`

### Path Parameters
- `report_id` (UUID, required): UUID of an existing report.

### Multipart Form Fields

| Field Name | Type | Required | Constraints / Description |
| :--- | :--- | :--- | :--- |
| `original_image` | Binary File | **Yes** | Full road observation image. Allowed formats: JPEG, PNG, WebP. Maximum size: 5 MB. |
| `cropped_image` | Binary File | **Yes** | Cropped pothole detection image. Allowed formats: JPEG, PNG, WebP. Maximum size: 5 MB. |

### Validation Rules
- **Magic Bytes Validation**: Verifies file headers (`\xff\xd8\xff` for JPEG, `\x89PNG\r\n\x1a\n` for PNG, `RIFF...WEBP` for WebP). Client-provided extensions and MIME types are never trusted alone.
- **Size Limits**: Maximum 5 MB (5,242,880 bytes) per image. Empty files are rejected.
- **Report Existence**: Checks that the report exists before uploading. Returns `404 Not Found` if missing.

### Object Path Structure & Scoping
Predictable object paths scoped cleanly to the report ID:
- Original: `reports/{report_id}/original{ext}`
- Cropped: `reports/{report_id}/cropped{ext}`

### Atomic Rollback & Partial Failure Handling
- If `original_image` uploads successfully but `cropped_image` upload fails, the uploaded original object is immediately deleted from Supabase Storage.
- If both uploads succeed but the database update/commit fails, both uploaded storage objects are cleaned up and the database transaction is rolled back.

### Environment Configuration

Configure in `.env`:
```env
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SECRET_KEY=your_supabase_service_role_key
SUPABASE_STORAGE_BUCKET=pothole-images
```

### Example Request

```http
POST /api/v1/reports/3fa85f64-5717-4562-b3fc-2c963f66afa6/images HTTP/1.1
Host: localhost:8000
Content-Type: multipart/form-data; boundary=----WebKitFormBoundary7MA4YWxkTrZu0gW

------WebKitFormBoundary7MA4YWxkTrZu0gW
Content-Disposition: form-data; name="original_image"; filename="road_view.jpg"
Content-Type: image/jpeg

<binary JPEG bytes>
------WebKitFormBoundary7MA4YWxkTrZu0gW
Content-Disposition: form-data; name="cropped_image"; filename="pothole_crop.png"
Content-Type: image/png

<binary PNG bytes>
------WebKitFormBoundary7MA4YWxkTrZu0gW--
```

### Example Response (`200 OK`)

```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "pothole_id": null,
  "observed_at": "2026-10-11T12:00:00Z",
  "latitude": 28.7041,
  "longitude": 77.1025,
  "heading_degrees": 180.5,
  "detection_confidence": 0.92,
  "bounding_box": {
    "x": 100,
    "y": 150,
    "width": 80,
    "height": 60
  },
  "image_url": "reports/3fa85f64-5717-4562-b3fc-2c963f66afa6/original.jpg",
  "crop_url": "reports/3fa85f64-5717-4562-b3fc-2c963f66afa6/cropped.png",
  "model_version": "yolo-v11x-pothole-v1",
  "created_at": "2026-10-11T12:00:05.123456Z"
}
```

### Error Responses
- **`400 Bad Request`**: Returned if an image is empty, exceeds 5 MB, or is not a valid JPEG/PNG/WebP file.
- **`404 Not Found`**: Returned if `report_id` does not exist in the database.
- **`422 Unprocessable Entity`**: Returned if `report_id` is not a valid UUID format or form fields are missing.
- **`500 Internal Server Error`**: Returned if a database or storage configuration error occurs. Secrets are masked.
- **`502 Bad Gateway`**: Returned if Supabase Storage is unreachable or times out.

---

## 14. Visual Similarity V1 Pipeline

The visual similarity pipeline provides a lightweight, modular perceptual comparison for pothole report crops stored in private Supabase Storage buckets.

### Algorithm & Architecture

1. **Private Storage Retrieval**:
   - `crop_url` object paths are retrieved securely using `SupabaseStorageService.download_file()`.
   - Credentials and signed URLs are never leaked in logs, error payloads, or API responses.

2. **Perceptual Hashing (pHash)**:
   - **Image Normalization**: The raw crop bytes are decoded via Pillow, converted to 8-bit grayscale (`L` mode), and resized to a standard $32 \times 32$ matrix using Lanczos resampling.
   - **2D Discrete Cosine Transform (DCT)**: A separable 2D DCT-II is computed across the $32 \times 32$ normalized pixel matrix using precomputed cosine tables:
     $$\text{DCT}(u, v) = \sum_{x=0}^{31} \sum_{y=0}^{31} f(x, y) \cos\left[\frac{(2x+1)u\pi}{64}\right] \cos\left[\frac{(2y+1)v\pi}{64}\right]$$
   - **Low-Frequency Coefficient Extraction**: Extracts the top-left $8 \times 8$ coefficients representing dominant structural features while discarding high-frequency noise.
   - **64-Bit Hash Construction**: Computes the median of the 63 AC coefficients (excluding the DC component at $[0, 0]$). Each bit in the 64-bit integer hash is set to `1` if the corresponding DCT coefficient exceeds the median, or `0` otherwise.

3. **Hamming Distance & Normalized Similarity**:
   - Computes bitwise XOR between two 64-bit hashes and counts differing bits ($d \in [0, 64]$).
   - Maps distance to a normalized similarity score in $[0.0, 1.0]$:
     $$\text{Similarity} = 1.0 - \frac{\text{HammingDistance}}{64.0}$$
   - Exact identical images yield $1.0$; completely inverted structures yield $0.0$.

### Association Pipeline Integration

Visual similarity integrates into `POST /api/v1/reports/{report_id}/associate`:
- **Heuristic Backward Compatibility**: Preserves spatial ($0.7 \times \text{distance}$) and temporal ($0.3 \times \text{time}$) scoring and the $0.75$ decision threshold. Visual similarity is an initial baseline signal and does not break existing heuristics.
- **Conditional Computation**: Visual similarity is only computed for spatially and temporally eligible candidates when crop images exist for both reports.
- **Database Persistence**: Qualifying associations persist the score in `associations.visual_similarity` ($[0.0, 1.0]$).
- **Idempotency & Duplicate Prevention**: Repeated calls to the associate endpoint prevent duplicate rows and update missing visual similarity if crops become available later.
- **Graceful Degradation**: If storage is unavailable, an image download fails, or an image is corrupt/unreadable, the service returns `None` and the association pipeline continues without failing.

### Configuration

Add the following environment variables to `.env`:

```env
# Visual Similarity V1
VISUAL_SIMILARITY_THRESHOLD=0.85
VISUAL_SIMILARITY_ENABLED=true
```

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `VISUAL_SIMILARITY_THRESHOLD` | `float` | `0.85` | Benchmark similarity threshold for matching pothole crops. |
| `VISUAL_SIMILARITY_ENABLED` | `bool` | `true` | Feature toggle to enable or disable visual comparison during report association. |

### Limitations & Roadmap

- **Viewpoint Sensitivity**: Perceptual hashing (pHash) evaluates structural frequency patterns. It is effective for detecting identical, near-identical, or slightly compressed crops.
- **Not Viewpoint Invariant**: pHash is not invariant to drastic changes in viewing angle, camera orientation, extreme lighting differences, or wet road reflections. It should not be treated as a definitive physical pothole re-identification system across arbitrary perspectives.
- **Future Evolution**: Future iterations will introduce deep metric learning embeddings (e.g., lightweight CNN/ViT contrastive embeddings) to enable robust viewpoint-invariant matching.
