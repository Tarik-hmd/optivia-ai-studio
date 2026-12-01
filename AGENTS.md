# Optivia AI Studio repository guide

## Scope

V2.4.2 is the stabilization baseline for the upcoming premium frontend redesign. Preserve the live backend, API contracts, processing options and existing browser-local projects. Keep changes incremental and use real API data. Keep credentials server-side and out of tracked files, client bundles and logs. Obtain approval before committing or pushing. Authentication, PostgreSQL, object storage, GPU workers, Redis, Stripe, credits and public deployment belong to V3.0.

## Architecture

- `api.py` is the FastAPI entry point. The upload and YouTube job handlers run a shared processing pipeline and expose in-memory status, progress and ETA. The service stores generated files under `exports/` relative to the backend working directory.
- `performance.py` handles job transcription with Faster-Whisper. Fast uses CUDA when available and falls back to CPU. High Quality uses CPU with a wider beam. `transcription.py` supports the legacy transcription path.
- `clip_engine.py`, `scoring.py`, `semantic_scoring.py` and `llm_client.py` handle selection and ranking. Semantic analysis uses the server-side `OPENAI_API_KEY` environment variable.
- `video_engine.py`, `face_tracking.py`, `subtitle_engine.py` and `animated_captions.py` handle vertical renders, OpenCV face tracking, subtitles and caption effects. `editor_api.py` serves editable sources, accepts trim and caption settings, and produces rendered downloads. `url_import.py` normalizes supported YouTube links and downloads media using yt-dlp and Node.js.
- `frontend/src/App.tsx` owns the dashboard, import flow, jobs, projects and clip views. `Landing.tsx` is the public entry view, `Editor.tsx` handles clip editing, and `services/api.ts` contains Axios job calls and wire types. Project history uses the `optivia.projects.v1` browser storage key. Preserve its existing data shape and optional editor and caption fields.

## Windows development

Run the backend from the repository root with Python 3.12. FFmpeg and ffprobe must be on PATH. The pinned headless OpenCV wheel supplies the face detector and Haar cascade without desktop GUI libraries. Use the validated NVIDIA driver, CUDA and cuDNN installation for hardware checks. On a fresh checkout, create the environment with `py -3.12 -m venv .venv312`. Keep the backend bound to loopback for local development.

```powershell
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000
```

The audit used Python 3.12.10 and Node.js 26.13.1. In a second terminal, use Node.js and the committed npm lockfile. Open `http://localhost:5173`, the allowed development origin. The API client targets `http://127.0.0.1:8000`.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --host localhost --port 5173 --strictPort
```

Run lint and the reproducible production build from `frontend/` after installing the lockfile. The build runs TypeScript and uses Vite's native config loader, which avoids bundling the Windows Tailwind native module.

```powershell
npm.cmd run lint
npm.cmd run build
```

## Contracts and verification

- The studio uses `GET /health`, multipart `POST /jobs` (file) or `POST /jobs/url` (URL), `GET /jobs/{job_id}`, and `GET /download/{job_id}/{filename}`. Both submission routes return HTTP 202 and a job ID. Preserve multipart names, option values, job states, progress and ETA, errors and result fields.
- The editor uses `GET /editor/{job}/{index}/source`, JSON `POST /editor/{job}/{index}/render` and `GET /editor/{job}/{index}/export/{token}`. Preserve relative media URLs, trim units, caption timing, style fields and render response shape.
- Preserve the existing `/analyze`, `/transcribe`, `/upload`, `/transcribe-audio` and `/process-video` routes. FastAPI exposes the current schema at `/openapi.json`. The pinned schema and exercised response examples live in `docs/api/`.
- From the root run `.\.venv312\Scripts\python.exe -m pytest -q`. Pytest discovers `tests/`. Root-level scripts are separate manual probes. In `frontend/`, run `npm.cmd run lint` and `npm.cmd run build`.
- Before accepting a redesign, repeat the V2.4.1 manual suite with real MP4 and YouTube inputs. Verify both analysis and quality modes, CUDA and CPU fallback, progress/ETA, Center/Smart/Tracking crops, all four caption modes, editor trim and style, all five output resolutions, downloads and restored browser-local history. Include loading and error states and verify keyboard access.
- Keep generated exports, virtual environments, caches, downloaded media, and frontend build output out of Git. The V2.4.2 index cleanup preserves the current local files. Root-level manual probes that depend on sample media require local copies on fresh checkouts.

## Legacy route security review

Keep the V2.4.2 service on loopback. Apply these changes in a follow-up before public deployment.

- `POST /transcribe` accepts a caller-selected server path. Restrict it to a dedicated ingest directory as an interim measure and require resolved-path containment for existing files, including links. The public replacement should accept a reference to an uploaded asset that the caller owns. Local integrations passing arbitrary paths would need to move those files under the ingest directory or migrate to uploaded asset IDs. The current studio uses `/jobs` and `/jobs/url`.
- `POST /upload` and `POST /transcribe-audio` read entire uploads into memory. Read in bounded chunks, enforce an explicit byte cap during streaming, clean up incomplete files, and enforce a request-body cap before multipart parsing at the application or ingress boundary. Preserve the success payloads and document HTTP 413 for callers that exceed the cap.
- Require ownership checks on jobs, previews, renders, and downloads before public exposure. Define disk quotas, export retention, concurrency limits, and media worker isolation. Job state is currently in memory and public deployment also requires durable job state and a policy for transcript excerpts sent to the configured AI provider.

## V2.4.2 verification baseline

- Python 3.12.10, Node.js 26.13.1 and FFmpeg 9.0.2 on Windows. The backend suite passed all 109 tests, including 21 new contract regression cases.
- `pip check` passed. A lockfile install, Oxlint and the TypeScript/Vite production build passed. Both React warnings from the V2.4.1 audit were resolved.
- A local audio sample transcribed on CUDA in Fast mode and on CPU in High Quality mode. A separate local video produced four Face Tracking points and a 720 × 1280 MP4 with the tracking crop. The full 12-case manual suite remains the acceptance gate for the redesign.
- The index cleanup removes 5,921 virtual environment entries and three local media entries. The environment and all three media files remain on disk. A filename and credential-pattern review of the remaining index found no credential candidates. Git history retains previously tracked files.
