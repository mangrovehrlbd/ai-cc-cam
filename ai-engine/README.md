# AI CCTV Workforce Monitoring — AI Engine

A standalone Python service that reads webcams, USB cameras and RTSP/IP cameras and turns the video into
standardised events: people, identified faces, entries and exits, zone transitions and experimental activity
indicators. It sends the events to the backend's internal API. The engine never touches PostgreSQL. It does
not record video, and it never decides attendance or discipline. The backend owns all business rules.

```
camera ─► CaptureWorker (thread, newest frame only, auto-reconnect)
            └─► CameraProcessor (thread per camera, TARGET_FPS)
                  YOLO person detection ─► ByteTrack ─► per-track state
                     ├─ face recognition (YuNet + SFace, rate-limited per track, voting)
                     ├─ zone polygons (debounced enter/exit)
                     ├─ virtual lines (entry/exit + direction certainty)
                     └─ activity indicators (rapid movement; phone = experimental, off)
                  EventEmitter (waits briefly for identity, dedupes) ─► SQLite queue
            DeliveryWorker (thread) ─► backend /api/v1/internal/* (retry, backoff, dead letters)
EngineManager: config sync, enrolment sync, health/status reports · Control API (FastAPI, :8100)
```

## What lives where

| Concern | Backend | AI engine |
|---|---|---|
| Cameras, zones, polygons, lines, thresholds | ✔ stored and edited (`zone_regions`, `crossing_lines`) | pulls `/internal/cameras/config` |
| Consent, face profile lifecycle | ✔ | builds and stores the encrypted templates |
| Event validation, identity acceptance, review queue | ✔ (`face_match_min_confidence`) | sends confidence and a review hint |
| Entry/exit and movement sessions, prolonged absence, alerts, reports | ✔ | — |
| Detection, tracking, recognition, geometry | — | ✔ |

## Setup (Windows / Linux, Python 3.11+)

```bash
cd ai-engine
py -3.12 -m venv .venv            # Linux: python3.12 -m venv .venv
.venv\Scripts\activate            # Linux: source .venv/bin/activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu   # CPU build (smaller)
pip install -r requirements.txt
copy .env.example .env            # then fill in the keys below
```

Models go in `models/` (git-ignored):

| File | Source |
|---|---|
| `yolo11n.pt` | downloaded automatically by Ultralytics on first run |
| `face_detection_yunet_2023mar.onnx` | https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet |
| `face_recognition_sface_2021dec.onnx` | https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface |

Required `.env` values:

* `BACKEND_API_KEY`: an admin creates it with `POST /api/v1/service-clients` (shown once).
* `DATA_ENCRYPTION_KEY`: a Fernet key that protects face templates and the cached camera config:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
  Without it, face recognition is disabled. If you lose it, everyone must be enrolled again.
* `CONTROL_API_KEY`: a long random string. Without it, every control endpoint except `/health` is disabled.

## Running

```bash
python -m app.main                 # pipelines + control API on 127.0.0.1:8100
```
On start the engine loads the models, syncs enrolments, fetches the camera config and starts one pipeline per
enabled camera. It re-polls every `CONFIG_POLL_SECONDS`. Cameras whose `config_version` changed are restarted,
and removed or disabled cameras are stopped. Two camera records that point at the same stream are refused, so
events are never counted twice. If the backend is down at start, the last config is used from an encrypted cache.

Offline development without a backend: `CONFIG_SOURCE=file`, then copy `config/cameras.example.yaml` to
`config/cameras.local.yaml`. Events are then kept in the local queue (`data/event_queue.db`).

### Webcam test window

```bash
python -m app.tools.webcam_test --list-devices
python -m app.tools.webcam_test --device 0 --demo-line          # local only, nothing is sent
python -m app.tools.webcam_test --device 0 --camera-id <uuid> --send
```
The window shows person boxes with track IDs and face status (green = confirmed, orange = needs review,
red = unknown), zones, lines with an arrow pointing to the entry side, recent events, and processing FPS,
inference time, CPU and memory. Keys: `q` quit · `p` pause · `t` send a test event · `c` clear log.
Nothing is recorded.

### Drawing zones and lines

```bash
python -m app.tools.draw_regions --device 0      # or --image snapshot.jpg
```
Click points, press `z` for a polygon or `l` for a line (you then click the entry side), and `q` to print JSON.
Replace the zone-id placeholders with real zone UUIDs and `PATCH /api/v1/cameras/{id}` with it.

### Enrolment (consent first)

1. An admin records consent in the backend (`POST /api/v1/employees/{id}/face-profile`), which creates a PENDING profile.
2. On the engine machine:
   ```bash
   python -m app.tools.enroll --list
   python -m app.tools.enroll --profile-id <uuid> --webcam 0 --samples 5   # or --images <folder>
   ```
   or `POST /enrollments/{profile_id}` on the control API with 3–20 images.
3. Each sample must show exactly one sharp face. The samples must match each other, and must not match another
   enrolled employee. The template is encrypted and written to `data/biometrics/`. The backend receives only
   the opaque reference `engine://<engine>/<profile>` and then activates the profile.

Sample images are processed in memory and never written to disk. When the backend revokes a profile or an
employee leaves, the template is deleted at the next enrolment sync.

## Identity rules

* Each face check is a vote only if the SFace similarity is ≥ `FACE_ACCEPT_SIMILARITY` (0.42) **and** it beats
  the second-best employee by `FACE_MIN_MARGIN`.
* An identity is **confirmed** after `FACE_MIN_VOTES` (2) consistent votes with no vote for anyone else. Only
  then does the engine send `identity_confidence ≥ 0.80`, which matches the backend default
  `face_match_min_confidence = 0.80`. Keep the two aligned.
* Weaker matches, single votes and conflicts are sent with `identity_confidence ≤ 0.79` and
  `review_status: PENDING_REVIEW`. The backend stores them unassigned for a supervisor to review.
* Faces that clearly match nobody produce `UNKNOWN_PERSON`. A track with no usable face is never given an identity.
* Track IDs are camera-local (`<camera>-<n>`). Nothing is linked across cameras.
* Movement events wait up to `IDENTITY_WAIT_SECONDS` for recognition and keep their real timestamp.

## Entry/exit and zones

* Zones: the foot point must stay inside for `ZONE_ENTER_SECONDS` to enter, and outside for
  `ZONE_EXIT_SECONDS` to exit. A lost track inside a zone produces `ZONE_EXITED` with `reason: track_lost`.
* Lines: a crossing is confirmed after `LINE_CONFIRM_SECONDS`, and crossing back cancels it as jitter. A short
  track or a shallow crossing gets `direction_certainty: LOW` and is sent as `PENDING_REVIEW`. A cooldown
  suppresses repeats.
* The engine does not infer attendance. Prolonged absence is computed by the backend from zone sessions.

## Activity indicators (experimental)

* `RAPID_MOVEMENT_ENABLED` sends `MOVEMENT_DETECTED` with `indicator: RAPID_MOVEMENT`, using speed in body heights per second.
* `PHONE_DETECTION_ENABLED` (default **off**) sends `POSSIBLE_PHONE_ACTIVITY` when a phone-like object is near
  the head for `PHONE_MIN_SECONDS`. Confidence is reduced and the event is marked `experimental` with a caveat.
  It is not a classification and must not be used on its own.

## Events

The engine sends the backend's `DetectionEventIn` format: a unique `event_id` (`evt-<hex>`), `camera_id`,
`event_type`, a UTC `timestamp`, `confidence`, `identity_confidence`, `tracking_id`, `zone_id`, `review_status`,
`evidence_reference` and `metadata`. Events go into a persistent SQLite queue first. The delivery worker sends
them in batches. A network failure means a retry with exponential backoff, and the backend is idempotent on
`event_id`, so no duplicates. A 422 batch is split up so one bad event is isolated and dead-lettered. Queue
size is capped, and low-value events are dropped first. Evidence (`EVIDENCE_ENABLED`, off by default) is a
person crop sent only for unknown or review events, never video.

## Control API (`X-Control-Key` required except `/health`)

| Method | Path | |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/status` | engine state, device, inference ms, CPU, memory, queue, delivery |
| GET | `/cameras` | config, health, FPS, dropped frames, capture state |
| POST | `/cameras/{id}/start` · `/stop` | manual start / pause (a pause survives config sync) |
| GET | `/cameras/{id}/preview.jpg` · `/stream` | annotated frame / MJPEG (live only) |
| POST | `/cameras/{id}/test-event` | queue a test event (`metadata.test_event = true`, PENDING_REVIEW) |
| POST | `/sync` | sync config and enrolments now |
| GET | `/events/recent` · `/queue` | recent events, queue stats and dead letters |
| GET | `/enrollments/pending` · POST `/enrollments/{profile_id}` | enrolment |

The API binds to `127.0.0.1` by default. Do not expose it publicly.

## Performance

`python -m app.tools.benchmark` writes `data/benchmark_report.md`. Measured on the development laptop
(Intel Core i5 10th-gen mobile CPU, 8 threads, 16 GB RAM, CPU only, 640×480, yolo11n):

| stage | mean | p95 |
|---|---|---|
| YOLO person detection | 45 ms | 47 ms |
| ByteTrack | 0.8 ms | 1.0 ms |
| face detect + embed (per person) | 2.8 ms | 3.7 ms |

That is about 20 FPS for one camera, or 2–3 cameras at 8 FPS on this CPU. All cameras share one detector, so
more cameras need a GPU (`INFERENCE_DEVICE=cuda:0`), a lower `TARGET_FPS`, or an exported OpenVINO/ONNX model.
In a live end-to-end run against the backend, a 15 FPS video was processed at 6.7 FPS. The engine drops
older frames instead of queueing them, so latency stays bounded.

## Tests

```bash
python -m pytest
```
52 tests cover:
* geometry, zones and line crossings (jitter, certainty, cooldown, lost tracks);
* identity voting and conflicts, event hold, dedupe and review hints;
* the persistent queue, and delivery through outage, auth failure, 422 isolation and evidence upload;
* capture reconnect, stream de-duplication and credential redaction;
* template encryption and revocation, and the encrypted config cache;
* control API authentication and camera lifecycle;
* an end-to-end pipeline with real ByteTrack;
* real-model tests: YOLO, enrolment and recognition, and rejection of bad samples;
* a contract test that validates real engine payloads with the backend's own Pydantic schema.

## Privacy and security

* Templates are Fernet-encrypted in `data/biometrics/`. No face images are stored, and no template ever leaves the engine.
* RTSP credentials are only in memory and in the encrypted config cache. Logs mask `user:pass@`, and
  `CameraConfig` never prints its URL.
* No video is stored. The preview stream is live only, behind the control key.
* Accuracy depends on lighting, camera angle and image quality. Every uncertain result goes to human review.

## Licensing

Ultralytics YOLO is licensed under **AGPL-3.0**. If you distribute this engine, or offer it as a network
service, while using Ultralytics, the AGPL terms apply unless you obtain an Ultralytics Enterprise license.
The detector is behind the `Detector` protocol (`app/detection/detector.py`), so you can swap it for a
differently licensed model. The OpenCV YuNet and SFace models are Apache-2.0 / MIT.
