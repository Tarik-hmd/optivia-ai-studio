# Optivia AI Studio repository guide

## Scope

V3.0.1 adds Supabase Auth, PostgreSQL-backed ownership, and security controls on top of V2.4.2. The Figma redesign is postponed. Preserve the existing visual identity and media processing behavior. Keep backend credentials server-side and out of tracked files, client bundles, and logs. Obtain approval before committing or pushing. Object storage, GPU workers, Redis, Stripe, credits and public deployment remain future work.

## Architecture

- `api.py` is the FastAPI entry point. The upload and YouTube job handlers run a shared processing pipeline and expose in-memory status, progress and ETA. The service stores generated files under `exports/` relative to the backend working directory.
- `performance.py` handles job transcription with Faster-Whisper. Fast uses CUDA when available and falls back to CPU. High Quality uses CPU with a wider beam. `transcription.py` supports the legacy transcription path.
- `clip_engine.py`, `scoring.py`, `semantic_scoring.py` and `llm_client.py` handle selection and ranking. Semantic analysis uses the server-side `OPENAI_API_KEY` environment variable.
- `video_engine.py`, `face_tracking.py`, `subtitle_engine.py` and `animated_captions.py` handle vertical renders, OpenCV face tracking, subtitles and caption effects. `editor_api.py` serves editable sources, accepts trim and caption settings, and produces rendered downloads. `url_import.py` normalizes supported YouTube links and downloads media using yt-dlp and Node.js.
- `frontend/src/AuthGate.tsx` gates studio and account routes using the Supabase session. `App.tsx` contains the existing dashboard and import workflow, and `Editor.tsx` handles clip editing. The authenticated API supplies project history. Preserve optional editor and caption fields. The old browser-local history is left on the device and is never assigned to a user automatically.
- `security.py` validates access tokens, signs scoped media tickets, and applies request limits. `ownership.py` implements PostgreSQL ownership queries. `account_api.py` exposes authenticated profiles, projects and tickets. The migration and environment setup are documented in `docs/authentication.md`.

## Windows development

Follow `docs/authentication.md` to configure the Supabase project, apply the database migration, and load the backend environment before starting the app. Run the backend from the repository root with Python 3.12. FFmpeg and ffprobe must be on PATH. The pinned headless OpenCV wheel supplies the face detector and Haar cascade without desktop GUI libraries. Use the validated NVIDIA driver, CUDA and cuDNN installation for hardware checks. On a fresh checkout, create the environment with `py -3.12 -m venv .venv312`. Keep the backend bound to loopback for local development.

```powershell
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

The audit used Python 3.12.10 and Node.js 26.13.1. In a second terminal, use Node.js and the committed npm lockfile. Open `http://localhost:5173`, the allowed development origin. The API client targets `http://127.0.0.1:8000`.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --configLoader native --host localhost --port 5173 --strictPort
```

Run lint and the reproducible production build from `frontend/` after installing the lockfile. The build runs TypeScript and uses Vite's native config loader, which avoids bundling the Windows Tailwind native module.

```powershell
npm.cmd run lint
npm.cmd run build
```

## Contracts and verification

- The studio uses `GET /health`, multipart `POST /jobs` (file) or `POST /jobs/url` (URL), `GET /jobs/{job_id}`, and `GET /download/{job_id}/{filename}`. Both submission routes return HTTP 202 and a job ID. Preserve multipart names, option values, job states, progress and ETA, errors and result fields.
- The editor uses `GET /editor/{job}/{index}/source`, JSON `POST /editor/{job}/{index}/render` and `GET /editor/{job}/{index}/export/{token}`. Preserve relative media URLs, trim units, caption timing, style fields and render response shape.
- The current routes require a Supabase bearer token, except for health/schema and the short-lived ticket option on media GET routes. Legacy `/transcribe` returns 410 after authentication. FastAPI exposes the current schema at `/openapi.json`. The schema and regression examples live in `docs/api/`.
- From the root run `.\.venv312\Scripts\python.exe -m pytest -q`. Pytest discovers `tests/`. Root-level scripts are separate manual probes. In `frontend/`, run `npm.cmd run lint` and `npm.cmd run build`.
- Before accepting an authenticated release, repeat the V2.4.1 manual suite with real MP4 and YouTube inputs. Verify both analysis and quality modes, CUDA and CPU fallback, progress/ETA, Center/Smart/Tracking crops, all four caption modes, editor trim and style, all five output resolutions, downloads and restored browser-local history. Include loading and error states and verify keyboard access. History from V3.0.1 is account-scoped. Older unowned rows and files require verified operator migration before they can appear.
- Keep generated exports, virtual environments, caches, downloaded media, and frontend build output out of Git. The V2.4.2 index cleanup preserves the current local files. Root-level manual probes that depend on sample media require local copies on fresh checkouts.

## Remaining production blockers

- Repeat live email signup, password recovery, token refresh, and two-account isolation against the deployment configuration before public release.
- Keep the service on loopback. Before public deployment establish HTTPS, trusted ingress request limits, distributed quotas and rate limits, worker isolation and network egress controls, durable scheduling, storage retention, and deletion of orphaned media. Semantic analysis can send transcript excerpts to the configured scoring provider.
- The legacy server-path transcription endpoint is disabled. Multipart legacy audio inputs now require a supported signature and bounded upload size. Review these contract changes with any remaining legacy clients.

## V2.4.2 verification baseline

- Python 3.12.10, Node.js 26.13.1 and FFmpeg 9.0.2 on Windows. The backend suite passed all 109 tests, including 21 new contract regression cases.
- `pip check` passed. A lockfile install, Oxlint and the TypeScript/Vite production build passed. Both React warnings from the V2.4.1 audit were resolved.
- A local audio sample transcribed on CUDA in Fast mode and on CPU in High Quality mode. A separate local video produced four Face Tracking points and a 720 × 1280 MP4 with the tracking crop. The full 12-case manual suite remains the acceptance gate for the redesign.
- The index cleanup removes 5,921 virtual environment entries and three local media entries. The environment and all three media files remain on disk. A filename and credential-pattern review of the remaining index found no credential candidates. Git history retains previously tracked files.

## V3.0.1 verification baseline

- All 109 original regression tests and 34 added security and contract cases passed locally. The added coverage exercises signed JWT validation, expired and invalid credentials, cross-account isolation, scoped media byte ranges, request limits, CORS, and invalid paths and destinations.
- TypeScript, Oxlint with warnings denied, the production build, and pip check passed.
- Applied the SQL migration in embedded PostgreSQL with local test users. Verified the RLS policies and the Psycopg runtime role for profile, project, and editor export ownership.
- Real media smoke checks passed for YouTube extraction, CUDA Fast transcription, Face Tracking at 720 × 1280, and all four FFmpeg caption styles.
- Live acceptance used a hosted Supabase development project with the app running locally. Verified registration and email confirmation, sign-in and sign-out, password recovery, token refresh, two-account isolation, and signed media expiry (HTTP 206 before expiry and HTTP 401 afterward). The user also confirmed real video generation, preview, editing, downloads, search, cancellation, and Free/Pro plan display.
