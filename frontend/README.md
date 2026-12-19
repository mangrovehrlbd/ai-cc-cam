# Workforce Monitoring — Frontend

Web console and employee portal for the AI CCTV workforce monitoring system. It talks to the
FastAPI backend (`../backend`) and, for live camera previews only, to the AI engine (`../ai-engine`)
through an authenticated server-side proxy.

Next.js 16 (App Router, Cache Components) · TypeScript · Tailwind CSS v4 · shadcn/ui · TanStack Query ·
React Hook Form + Zod · Recharts · Lucide.

## Setup

```bash
npm install
cp .env.example .env.local     # then edit the values
npm run dev                    # http://localhost:3000
```

| Variable | Where | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | browser | Backend API base, e.g. `http://localhost:8000/api/v1`. The WebSocket is `…/ws/dashboard` on the same host. |
| `API_URL` | server | Backend address used by the preview proxy to validate tokens (defaults to `NEXT_PUBLIC_API_URL`). |
| `AI_ENGINE_URL` | server | AI engine control API, e.g. `http://127.0.0.1:8100`. |
| `AI_ENGINE_CONTROL_KEY` | server | The engine's `CONTROL_API_KEY`. Never sent to the browser. |

The backend's `CORS_ORIGINS` must include the frontend origin (`http://localhost:3000` by default).

Scripts: `npm run dev`, `npm run build`, `npm start`, `npm run lint`, `npm run typecheck`,
`npm run gen:api` (regenerates `lib/api/schema.d.ts` from a running backend's OpenAPI schema; run
it after backend API changes so type errors show what to update).

## Areas and access

| Area | Routes | Who |
| --- | --- | --- |
| Management console | `/dashboard`, `/employees`, `/cameras`, `/zones`, `/live-monitoring`, `/movement-logs`, `/outside-activities`, `/alerts`, `/reports`, `/settings` | Users with `dashboard:read` (Admin, Supervisor). Navigation, pages and actions are filtered by the permissions returned by `/auth/me`. |
| Employee portal | `/employee-portal`, `/employee-portal/movements`, `/employee-portal/history` | Every signed-in user with a linked employee record. Shows only the user's own movements (`/auth/me/movements`) and own requests (`/submissions`, scoped by the backend). No camera footage, evidence or AI details. |

Employees who open a console URL are redirected to the portal. The backend enforces every
permission again; the UI filtering is only for clarity.

## How it works

- **API client** (`lib/api/client.ts`): one `fetch` wrapper that adds the access token, refreshes it
  once on `401` (refresh tokens rotate; refreshes are serialised across tabs with a Web Lock),
  turns backend errors (`{error:{code,message,details}}`) into `ApiError`, and downloads PDF/Excel exports.
  Types come from the backend OpenAPI schema (`lib/api/schema.d.ts`); no endpoints are invented.
- **Auth** (`lib/auth`): tokens are kept in `localStorage`; authenticated pages render in the browser
  only. Signing out in one tab signs out all tabs.
- **Live updates** (`lib/live/live-feed.tsx`): one WebSocket per console session. Backend events
  (`detection_event.*`, `alert.*`, `camera.status`, `presence.changed`, …) invalidate the matching
  queries, so tables and cards refresh without polling. It pauses when the console is not visible.
- **Camera previews** (`app/api/engine/[...path]/route.ts`): the AI engine's control API needs a
  secret key, so the browser calls this route instead. It validates the user's token with the backend,
  checks the permission for the requested path (allow-list: status, cameras, preview JPEG, recent
  events, test event) and forwards with the key. If the engine is not configured or not running,
  pages show a clear "no preview" placeholder; footage is never simulated.
- **Webcam testing** (Live monitoring → Webcam testing): an optional local browser preview that
  sends nothing anywhere, plus a "Send test event" button. Test events are marked `test_event` by
  the engine and labelled **Test** everywhere, so they are never mistaken for real detections.

## Data and fairness rules reflected in the UI

- No hard-coded metrics, employee lists or mock data: every number comes from the backend.
- Camera passwords are write-only: forms never show them and stream URLs are masked.
- Low-confidence identities stay "Unknown" / "Pending review" until a person verifies them, with a
  required note; corrections are kept in the event's history.
- Alerts are indicators for review. Differences between an employee's submitted plan and detected
  times are shown neutrally and never labelled as misconduct.
- Phone-activity indicators are labelled experimental and are off unless enabled in Settings.

## Structure

```
app/(console)/…        console pages (layout = auth gate + live feed + shell)
app/employee-portal/…  employee self-service pages
app/api/engine/…       authenticated AI-engine preview proxy (server only)
app/login              sign-in
components/ui          shadcn/ui primitives
components/common      tables, filters, states, badges, charts, dialogs
components/layout      console and portal shells
features/…             page-specific building blocks (employees, cameras, movements, submissions, settings, portal)
lib/                   API client, auth, live feed, formatting, hooks
```
