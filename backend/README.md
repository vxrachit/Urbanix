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

Run the test suite offline without live database credentials:

```powershell
pytest
```

Run with detailed verbose output:

```powershell
pytest -v
```

### Optional Live Database Integration Test

To optionally verify connectivity against a live Supabase instance with PostGIS enabled:

```powershell
$env:DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE"
$env:RUN_INTEGRATION_TESTS="1"
pytest tests/test_db_integration.py
```

---

## 8. Running the Development Server

Start the FastAPI application locally:

```powershell
uvicorn app.main:app --reload
```

The health check endpoint is available at:
`http://localhost:8000/health`
(Does not require a live database connection to report healthy status).
