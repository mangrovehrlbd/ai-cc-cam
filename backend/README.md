# AI CCTV Workforce Monitoring — Backend

FastAPI backend for an AI-powered CCTV workforce monitoring system. It manages employees, cameras, zones,
AI detection events, entry/exit and indoor movement, outside-movement submissions, alerts, reports and live
dashboard updates.

* It is **independent of the fingerprint attendance system**. There is no integration, and camera detections
  are not treated as proof of attendance.
* Video is processed by a **separate AI engine** (webcam or RTSP). The engine sends JSON events to this API.
  No video processing runs inside FastAPI.
* AI output is treated as **indicators for human review**. Uncertain faces are never assigned to an employee,
  and alerts never label anyone as violating a policy.

## Stack

Python 3.11+ · FastAPI · PostgreSQL · SQLAlchemy 2.x · Alembic · Pydantic v2 · JWT (PyJWT) · bcrypt ·
Fernet encryption · WebSocket · openpyxl / reportlab (Excel/PDF) · pytest

## Project structure

```
backend/
  app/
    api/
      deps.py               # auth, RBAC, API-key auth, pagination dependencies
      v1/router.py
      v1/endpoints/         # auth, users, employees, cameras, events, movements,
                            # submissions, alerts, reports, dashboard (+WebSocket), admin, internal
    core/                   # config, security (JWT, hashing, encryption), permissions, errors, rate limit
    database/               # engine/session, declarative base, portable column types
    models/                 # SQLAlchemy models + enums
    schemas/                # Pydantic request/response models
    repositories/           # query helpers (parameterised SQLAlchemy queries)
    services/               # business logic (movement engine, ingestion, alerts, reports, ...)
    middleware/             # request ID, access log, security headers
    utils/                  # time zone helpers, Excel/PDF exporters
    main.py                 # app factory, lifespan, background monitor
    seed.py                 # development seed data
  migrations/               # Alembic (initial schema + system roles)
  tests/                    # pytest suite (SQLite by default, PostgreSQL via TEST_DATABASE_URL)
```

## Setup

1. **Requirements:** Python 3.11+ and PostgreSQL 14+ (production). For local development you can skip
   PostgreSQL and step 2: set `DATABASE_URL=sqlite:///./cctv_dev.db` in `.env` and the database is a
   file in this folder (WAL mode, delete the `cctv_dev.db*` files to start over). Use PostgreSQL in production.
2. **Create a database:**
   ```sql
   CREATE USER cctv WITH PASSWORD 'change-me';
   CREATE DATABASE cctv_monitoring OWNER cctv;
   ```
3. **Install:**
   ```bash
   cd backend
   python -m venv .venv
   .venv\Scripts\activate          # Windows   (Linux/macOS: source .venv/bin/activate)
   pip install -r requirements.txt
   ```
4. **Configure:** copy `.env.example` to `.env` and set `DATABASE_URL`, `JWT_SECRET_KEY`,
   `FIELD_ENCRYPTION_KEY` and `CORS_ORIGINS`. The example file shows how to generate the keys.
   Secrets are read only from the environment. **Back up `FIELD_ENCRYPTION_KEY`**: without it, stored
   camera passwords and enrolment references cannot be decrypted.
5. **Migrate:** `alembic upgrade head`. This creates all tables and the system roles
   (ADMIN, SUPERVISOR, EMPLOYEE).
6. **Seed development data (optional, refuses to run in production):** `python -m app.seed`.
   This creates zones, departments, sample employees, a webcam test camera, admin, supervisor and employee
   logins, and an AI-engine API key, which is printed once.
7. **Run:**
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
   Interactive API docs: http://localhost:8000/docs (Swagger) and `/redoc`. Docs are disabled when
   `ENVIRONMENT=production`.

## Tests

```bash
pytest                                                    # in-memory SQLite (fast)
TEST_DATABASE_URL=postgresql+psycopg://user:pw@host/cctv_test pytest   # PostgreSQL via Alembic migrations
```
The suite (67 tests) covers authentication and RBAC, the identity-safety rules, the entry/exit and zone
state machine (missing events, duplicates, overnight, out-of-order replay), review and corrections,
submissions compared against CCTV, alerts and monitoring, reports and exports, WebSocket, evidence access
and security behaviour. It passes on both SQLite and PostgreSQL 16.
**Use a dedicated test database:** the suite drops and recreates the schema.

## Roles & permissions

| Role | Purpose |
|---|---|
| `ADMIN` | Everything: users, biometrics, cameras, corrections, settings, AI service keys, audit log |
| `SUPERVISOR` | Monitoring, event review, alert review, submission review, reports (no biometrics or corrections) |
| `EMPLOYEE` | Submit and view **own** outside-movement submissions only (user must be linked to an employee) |

Permissions are stored per role (`GET /api/v1/roles`). An admin can change the SUPERVISOR and EMPLOYEE
permission sets with `PUT /api/v1/roles/{id}`.

## Core rules (how the data is derived)

**Identity safety.** An event is attributed to an employee (`AUTO_ACCEPTED`) only if all of these hold:
identity confidence ≥ `face_match_min_confidence`, the employee is ACTIVE, and the employee has an ENROLLED
face profile with recorded consent. Otherwise the event is stored as `PENDING_REVIEW` with
`employee_id = null`. The AI's suggestion is kept in `reported_employee_id`. A reviewer can mark it
`VERIFIED` (optionally choosing another employee) or `REJECTED`.

**Immutability.** The AI-reported fields of a detection event never change. Reviews change only the review
fields, and every review or manual correction is written to `correction_records`. All of these actions are
also written to `audit_logs`.

**Entry/exit.** EXIT → ENTRY creates an OUTSIDE session. The engine handles these cases:
* two exits in a row → the earlier session becomes `INCOMPLETE` with the `MISSING_ENTRY` flag;
* two entries in a row → an `INCOMPLETE` session with the `MISSING_EXIT` flag;
* repeated events within `event_dedupe_seconds` → ignored;
* exit and re-entry on different local days → `OVERNIGHT` (an end-of-day departure, excluded from
  outside-duration totals).

Events that arrive late, and review decisions, trigger a **replay** of that employee's day. Manual or
corrected sessions are never removed by a replay. Presence (INSIDE/OUTSIDE/UNKNOWN) is derived from these
sessions.

**Indoor zones.** ZONE_ENTERED → ZONE_EXITED gives a zone session. Entering another zone closes the current
one (`IMPLICIT_CLOSE`), and leaving the premises closes all of them. Camera tracking IDs are camera-local and
are **never** used to link identities across cameras.

**Corrections.** Administrators can add manual sessions (`POST /movements/sessions`) or correct and void
sessions (`POST /movements/sessions/{id}/correct`) with a mandatory reason.

## AI engine integration (internal API)

The AI engine authenticates with `X-API-Key: <key>`. Keys are created with `POST /api/v1/service-clients`;
the key is shown once and only an HMAC of it is stored. Keys can be rotated and deactivated.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/internal/events` | Send one detection event (idempotent on `event_id`) |
| POST | `/api/v1/internal/events/batch` | Send up to 500 events (processed in time order, each in isolation) |
| POST | `/api/v1/internal/cameras/{id}/health` | Heartbeat / health (`ONLINE`, `DEGRADED`, `OFFLINE`, metrics) |
| GET | `/api/v1/internal/cameras/config` | Enabled cameras incl. `stream_url` with credentials and `config_version` |
| GET | `/api/v1/internal/enrollments` | Consented PENDING/ENROLLED face profiles (revoked ones are omitted, so the engine must delete their templates) |
| POST | `/api/v1/internal/enrollments/{profile_id}/result` | Report the enrolment outcome and template reference |
| POST | `/api/v1/internal/status` | Report processing status (read by admins via `GET /api/v1/ai-service/status`) |
| GET | `/api/v1/internal/zones` | Active zones (id, name, type, restricted flag, max dwell) |
| POST | `/api/v1/internal/evidence` | Upload an evidence snapshot (multipart `camera_id` + `file`, JPEG/PNG, max `MAX_EVIDENCE_SIZE_BYTES`); returns `{"evidence_ref"}` |

**Event format.** Webcam and IP cameras use the same format:
```json
{
  "event_id": "cam1-1734251234-00042",
  "camera_id": "uuid",
  "employee_id": "uuid or null",
  "event_type": "ENTRY_DETECTED",
  "timestamp": "2026-12-15T09:01:22+06:00",
  "zone_id": "uuid or null (defaults to the camera's zone)",
  "confidence": 0.93,
  "identity_confidence": 0.88,
  "tracking_id": "camera-local track id",
  "evidence_ref": "cam1/2026-12-15/000042.jpg",
  "metadata": {}
}
```
Event types: `PERSON_DETECTED`, `FACE_RECOGNIZED`, `UNKNOWN_PERSON`, `ENTRY_DETECTED`, `EXIT_DETECTED`,
`ZONE_ENTERED`, `ZONE_EXITED`, `MOVEMENT_DETECTED`, `POSSIBLE_PHONE_ACTIVITY`, `CAMERA_DISCONNECTED`.
Timestamps must include a timezone offset. `evidence_ref` (alias `evidence_reference`) is the value returned
by `/internal/evidence`. Optional `review_status: "PENDING_REVIEW"` lets the engine flag an uncertain event
(conflicting faces, unclear crossing direction); the backend then never auto-assigns the employee. The engine
cannot force auto-acceptance: `AUTO` is only a hint, the backend threshold (`face_match_min_confidence`) decides.

**Camera geometry.** Cameras carry `zone_regions` (`[{zone_id, polygon: [[x,y],...]}]`, 3–64 points) and
`crossing_lines` (`[{line_id, name, start: [x,y], end: [x,y], entry_side: "left"|"right", zone_id?}]`) in
normalised 0..1 image coordinates (origin top-left). `entry_side` is relative to the start→end direction.
Changing them bumps `config_version`, so the engine reloads the camera. Zones must exist and be active.

**Webcam prototype.** Register a camera with `camera_type: "WEBCAM"`, `source_identifier: "0"` (the device
index) and `is_test_device: true`. The AI engine reads `source_identifier` from `/internal/cameras/config`.
The backend has no dependency on any specific webcam.

## Biometric data handling

* No raw face images or embeddings are stored in this database.
* Enrolment is an explicit workflow:
  1. An admin records consent (`POST /employees/{id}/face-profiles`, `consent_obtained: true`).
  2. The AI engine enrols the face and reports a **reference** (a pointer into its own secure template store).
     The reference is encrypted at rest with Fernet.
  3. Revoking a profile removes the reference, and the profile stops being distributed to the engine.
* Only the `biometrics:*` permissions (ADMIN by default) can view or manage profiles, and every view is
  audited.

## Security summary

* bcrypt password hashing and a password strength policy.
* Short-lived JWT access tokens and **rotating single-use refresh tokens**. Logout revokes both.
* RBAC on every endpoint. Employees can only access their own submissions.
* Pydantic validation, and only parameterised SQLAlchemy queries (LIKE wildcards are escaped).
* Rate limiting on login and refresh (per IP) and on ingestion (per key and IP). This limiter is in-process,
  so use a shared store (for example Redis) if you run several instances.
* CORS is restricted to `CORS_ORIGINS`. Security headers are set, and API responses are `no-store`.
* RTSP passwords are write-only and encrypted. They are only sent, assembled into the stream URL, to an
  authenticated AI engine, and are never logged.
* Evidence is served through **short-lived signed links**, with protection against path traversal. Issuing
  and downloading links are both audited.
* Excel exports neutralise formula injection.
* Data retention is configurable (events, evidence files, audit logs, resolved alerts). The purge runs daily
  in the background or on demand (`POST /maintenance/purge`).
* Uniform error body: `{"error": {"code", "message", "details", "request_id"}}`.

## Configurable thresholds (`GET/PATCH /api/v1/settings`)

`face_match_min_confidence`, `event_dedupe_seconds`, `prolonged_outside_minutes`, `frequent_exit_count`,
`break_max_minutes`, `designated_zone_absence_minutes`, `camera_offline_after_seconds`,
`unknown_person_min_confidence`, `phone_activity_alerts_enabled` (off by default),
`phone_activity_min_confidence`, `submission_match_tolerance_minutes` and the `retention_*_days` values.
Each value is type- and range-validated, and every change is audited. Zones can also set their own
`max_dwell_minutes` and `is_restricted`.

## Background monitoring

When `ENABLE_BACKGROUND_JOBS=true`, a loop runs every `MONITOR_INTERVAL_SECONDS` in a worker thread. It:
* marks cameras with stale heartbeats as OFFLINE (and raises an alert);
* raises prolonged-outside indicators (skipped when a matching submission explains the absence);
* raises break-area overstay and designated-zone absence indicators;
* refreshes submission comparisons.

The same checks can be run manually with `POST /api/v1/maintenance/run-checks`. If you run several API
instances, enable the loop on one instance only. Alerts are deduplicated in any case.

## Live updates (WebSocket)

Connect to `ws://host/api/v1/ws/dashboard` and send `{"token": "<access token>"}` as the first message
(`?token=` is also accepted). The token needs the `dashboard:read` permission. Messages have the shape
`{"type", "timestamp", "data"}`, with these types: `detection_event.created`, `detection_event.reviewed`,
`alert.created`, `alert.updated`, `camera.status`, `presence.changed`, `movement_session.updated`,
`submission.updated`. Messages are sent only after the database transaction commits. Send `ping` to receive
`pong`.

## API endpoint reference (`/api/v1`)

Full request and response schemas are at `/docs`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password` |
| Users & roles | `GET/POST /users`, `GET/PATCH /users/{id}`, `POST /users/{id}/reset-password`, `GET /roles`, `GET /roles/permissions`, `PUT /roles/{id}`, `GET /audit-logs` |
| Departments | `GET/POST /departments`, `GET/PATCH /departments/{id}` |
| Employees | `GET/POST /employees` (search `q`, `department_id`, `status`, `presence_status`, `designation`, paging), `GET/PATCH /employees/{id}`, `POST /employees/{id}/deactivate`, `POST /employees/{id}/activate`, `PUT/GET/DELETE /employees/{id}/photo`, `GET /employees/{id}/timeline` |
| Face enrolment | `GET/POST /employees/{id}/face-profiles`, `POST /face-profiles/{id}/revoke` |
| Zones | `GET/POST /zones`, `GET /zones/types`, `GET/PATCH /zones/{id}` |
| Cameras | `GET/POST /cameras`, `GET/PATCH /cameras/{id}`, `POST /cameras/{id}/enable`, `POST /cameras/{id}/disable`, `GET/POST /cameras/{id}/health` |
| Detection events | `GET /events` (filters), `GET /events/review-queue`, `GET /events/{id}`, `POST /events/{id}/review`, `GET /events/{id}/corrections`, `POST /events/{id}/evidence-link`, `GET /evidence/{token}` |
| Movement | `GET/POST /movements/sessions`, `GET /movements/sessions/{id}`, `POST /movements/sessions/{id}/correct`, `GET /movements/sessions/{id}/corrections`, `GET /movements/presence` |
| Submissions | `GET /submissions/categories`, `GET/POST /submissions`, `GET/PATCH /submissions/{id}`, `POST /submissions/{id}/cancel`, `POST /submissions/{id}/review`, `POST /submissions/{id}/compare` |
| Alerts | `GET /alerts` (filters, `active_only`), `GET /alerts/types`, `GET /alerts/{id}`, `POST /alerts/{id}/review` |
| Reports (`format=json\|xlsx\|pdf`, `period=daily\|weekly\|monthly\|custom`) | `GET /reports/movement`, `/reports/entry-exit`, `/reports/outside-duration`, `/reports/zone-duration`, `/reports/break-movement`, `/reports/camera-activity`, `/reports/unknown-detections` |
| Dashboard | `GET /dashboard/summary`, `GET /dashboard/recent-events`, `GET /dashboard/cameras`, `WS /ws/dashboard` |
| Admin | `GET/PATCH /settings`, `POST /maintenance/run-checks`, `POST /maintenance/purge`, `GET/POST /service-clients`, `POST /service-clients/{id}/rotate-key`, `POST /service-clients/{id}/activate`, `POST /service-clients/{id}/deactivate`, `GET /ai-service/status` |
| AI engine | see "AI engine integration" above |
| Health | `GET /health`, `GET /health/ready` |

## Submission ↔ CCTV comparison

Each submission is matched to the detected OUTSIDE session that starts closest to its departure time, within
`submission_match_tolerance_minutes`. The match status is one of: `NOT_STARTED`, `AWAITING_EXIT`,
`OUT_AS_PLANNED`, `MATCHED`, `LATE_RETURN`, `NO_EXIT_DETECTED`, or `NOT_APPLICABLE` (for rejected or
cancelled submissions). The comparison details include the departure and return deviation in minutes.
Comparisons are recalculated on every relevant event, correction or review, and periodically.
