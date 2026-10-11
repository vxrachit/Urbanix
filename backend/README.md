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
