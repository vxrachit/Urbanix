# Urbanix Admin Dashboard (Next.js)

Operational admin console for the **Urbanix** pothole detection, geospatial deduplication, and RBAC backend.

## Architecture

- **Framework**: Next.js (App Router, TypeScript, Tailwind CSS v4)
- **Backend Proxy**: `src/app/api/proxy/[...path]/route.ts` forwards requests server-side to `URBANIX_API_BASE_URL` (defaults to `https://urbanix-api.vxrachit.is-a.dev`), avoiding browser CORS restrictions and supporting JSON, multipart uploads, binary survey media, and NDJSON streaming.
- **Auth**: Supports administrator credential login (`POST /api/v1/admin/login`) and direct Supabase Bearer JWT verification (`GET /api/v1/admin/me`).

## Pages & Real Backend Integrations

| Route | Capabilities | Backend Endpoints |
| :--- | :--- | :--- |
| `/` | System KPIs, deduplication donut chart, entity bar chart, node health, recent potholes | `GET /health`, `GET /api/v1/detect/health`, `GET /api/v1/admin/stats`, `GET /api/v1/admin/potholes`, `GET /api/v1/admin/admins` |
| `/potholes` | Issue monitoring table, search, status filter, pagination, lifecycle updates | `GET /api/v1/admin/potholes`, `PATCH /api/v1/admin/potholes/{pothole_id}` |
| `/reports` | Spatial nearby search, user submission history, report creation, image upload, duplicate association | `GET /api/v1/reports/nearby`, `GET /api/v1/reports/me`, `POST /api/v1/reports`, `POST /api/v1/reports/{id}/images`, `POST /api/v1/reports/{id}/associate` |
| `/pipeline` | Live 7-stage NDJSON streaming pipeline + standalone YOLOv8s file/URL detector with canvas box overlay | `POST /api/v1/pipeline/process-image/stream`, `POST /api/v1/detect/image`, `POST /api/v1/detect/url` |
| `/video-surveys` | Road `.mp4` + 1-Hz `.csv` telemetry processor, annotated video player, incident & frame viewer | `POST /api/v1/reports/video-survey`, `GET /api/v1/reports/video-survey/{survey_id}/*` |
| `/admins` | RBAC administrator listing and Superadmin CRUD | `GET/POST /api/v1/admin/admins`, `PATCH/DELETE /api/v1/admin/admins/{admin_id}` |

## Development

```bash
cd "admin dashboard"
cp .env.example .env.local
npm install
npm run dev
```
