from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile, File
import tempfile
import os
from pydantic import BaseModel
from main import analyze_transcript
from transcription import transcribe_audio
from clip_engine import sliding_windows, build_clips
from clip_engine import time_based_windows
from video_engine import export_clip, export_vertical_clip
from subtitle_engine import generate_srt, get_clip_segments
from video_engine import add_subtitles
from fastapi.responses import FileResponse
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from uuid import uuid4
from video_engine import validate_video
import subprocess
import shutil
from clip_engine import build_ai_clips
from fastapi import Form
import os
from llm_client import create_llm_client
from openai import RateLimitError, InternalServerError
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
import asyncio
from performance import transcribe_fast
from starlette.concurrency import run_in_threadpool
from ownership import get_store, require_job
from security import (AUDIO_LIMIT, UPLOAD_LIMIT, RequestLimits, current_user,
                      limited_work, media_user, private_path)

_job_context = ContextVar('job_context', default=None)
_jobs = {}
_jobs_lock = Lock()
_executor = ThreadPoolExecutor(max_workers=1)

class JobCancelled(HTTPException):
    def __init__(self):
        super().__init__(409, "Processing cancelled")


def start_job(job):
    with _jobs_lock:
        if _jobs[job]["status"] == "cancelled":
            return False
        _jobs[job]["status"] = "running"
        return True


def finalize_job(job):
    with _jobs_lock:
        state = _jobs[job]
        if state.get("_cancel_requested"):
            raise JobCancelled()
        state["_finishing"] = True


def fail_job(job, error, fallback):
    with _jobs_lock:
        state = _jobs[job]
        cancelled = state.get("_cancel_requested", False)
        if not cancelled:
            now = monotonic()
            if state["stage"] != "failed":
                state["timings"][state["stage"]] = round(now - state["_stage_start"], 2)
                state["_stage_start"] = now
            state.update(status="failed", stage="failed", progress=0, completed=0, total=0,
                         eta_seconds=None, error=str(error.detail) if isinstance(error, HTTPException) else fallback)
            return
    shutil.rmtree(Path("exports") / job, ignore_errors=True)
    with _jobs_lock:
        _jobs[job].update(status="cancelled", stage="cancelled", eta_seconds=None)


def report(stage, progress, completed=0, total=0):
    job = _job_context.get()
    if job is None:
        return
    now = monotonic()
    with _jobs_lock:
        state = _jobs[job]
        if state.get("_cancel_requested"):
            raise JobCancelled()
        if state['stage'] != stage:
            previous = state['stage']
            state['timings'][previous] = round(now - state['_stage_start'], 2)
            state['_stage_start'] = now
        state.update(stage=stage, progress=progress, completed=completed, total=total)
        if stage == 'exporting' and completed and total:
            state['eta_seconds'] = round((now-state['_stage_start'])/completed*(total-completed))
        else:
            state['eta_seconds'] = None


app = FastAPI()

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "Optivia AI Studio",
        "version": "2.4.0"
    }

MAX_UPLOAD_SIZE = UPLOAD_LIMIT

origins = [origin.strip() for origin in os.getenv("OPTIVIA_CORS_ORIGINS", "http://localhost:5173").split(",")
           if origin.strip()]
if any(not origin.startswith(("https://", "http://localhost:", "http://127.0.0.1:"))
       or "*" in origin or origin.endswith("/") for origin in origins):
    raise RuntimeError("Configure explicit Optivia CORS origins")
app.add_middleware(RequestLimits)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Range"],
    expose_headers=["Content-Range", "Accept-Ranges"],
)
class TranscriptRequest(BaseModel):
    text: str
    min_words: int = 8
    max_words: int = 25

@app.post("/analyze")
def analyze(request: TranscriptRequest, user: str = Depends(current_user)):
    limited_work(user)

    if request.min_words < 1:
        raise HTTPException(
            status_code=400,
            detail="min_words must be at least 1"
        )

    if request.min_words > request.max_words:
        raise HTTPException(
            status_code=400,
            detail="min_words cannot be greater than max_words"
        )
    if request.max_words < 1:
        raise HTTPException(
            status_code=400,
            detail="max_words must be at least 1"
        ) 
    results = analyze_transcript(
        request.text,
        request.min_words,
        request.max_words
    )

    return results

@app.post("/transcribe", status_code=410)
def transcribe(file_path: str, user: str = Depends(current_user)):
    raise HTTPException(410, "Server paths are no longer accepted; upload audio instead")

def safe_upload_name(name):
    return bool(name and len(name) <= 255 and name.strip() == name
                and all(char not in '/\\\\:' and ord(char) >= 32 and ord(char) != 127 for char in name))


async def stream_audio(file, output=None):
    supported = {
        ".mp3": {"audio/mpeg", "audio/mp3"},
        ".wav": {"audio/wav", "audio/x-wav", "audio/wave"},
        ".m4a": {"audio/mp4", "audio/x-m4a", "video/mp4"},
    }
    extension = Path(file.filename or "").suffix.lower()
    if not safe_upload_name(file.filename) or extension not in supported or file.content_type not in (
        supported.get(extension, set()) | {"application/octet-stream"}
    ):
        raise HTTPException(400, "Upload an MP3, WAV or M4A audio file")
    first = await file.read(16)
    valid = {
        ".mp3": first.startswith(b"ID3") or len(first) >= 2 and first[0] == 255 and first[1] & 224 == 224,
        ".wav": first.startswith((b"RIFF", b"RF64")) and first[8:12] == b"WAVE",
        ".m4a": first[4:8] == b"ftyp",
    }
    if not valid[extension]:
        raise HTTPException(400, "Invalid audio format")
    size = 0
    chunk = first
    while chunk:
        size += len(chunk)
        if size > AUDIO_LIMIT:
            raise HTTPException(413, "Audio exceeds the allowed size")
        if output is not None:
            await run_in_threadpool(output.write, chunk)
        chunk = await file.read(1024 * 1024)
    return size


@app.post("/upload")
async def upload_audio(file: UploadFile = File(...), user: str = Depends(current_user)):
    limited_work(user)
    try:
        size = await stream_audio(file)
        return {"filename": file.filename, "content_type": file.content_type, "size_bytes": size}
    finally:
        await file.close()

@app.post("/transcribe-audio")
async def transcribe_uploaded_audio(file: UploadFile = File(...), user: str = Depends(current_user)):
    limited_work(user)
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            delete=False,
        ) as temp_file:
            temp_path = temp_file.name
            await stream_audio(file, temp_file)

        transcription = await run_in_threadpool(transcribe_audio, temp_path)

        analysis = analyze_transcript(
            transcription["text"]
        )

        windows = time_based_windows(
            transcription["segments"],
            min_duration=10,
            max_duration=60
        )

        clips = build_clips(
            windows,
            min_duration=10,
            max_duration=60,
            top_n=5
        )

        return {
            "transcription": transcription,
            "analysis": analysis,
            "clips": clips,
        }

    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
        await file.close()




@app.post("/process-video")
async def legacy_process_video(file: UploadFile = File(...), mode: str = Form("keywords"),
                               language: str = Form("auto"), crop_mode: str = Form("center"),
                               resolution: str = Form("original"), user: str = Depends(current_user),
                               store=Depends(get_store)):
    limited_work(user)
    result = await process_video(file, mode, language, crop_mode, resolution)
    job = result["job_id"]
    await run_in_threadpool(store.create, user, job)
    await run_in_threadpool(store.complete, user, job, file.filename, result)
    return result


async def process_video(file: UploadFile = File(...), mode: str = Form("keywords"), language: str= Form("auto"), crop_mode: str = Form("center"), resolution: str = Form("original")):

    if resolution not in ("original","1280","1920","2560","3840") or crop_mode not in ("center", "smart", "tracking"):
        await file.close()
        raise HTTPException(422, "Invalid crop mode")

    if language not in ("auto", "en", "fr", "es", "ar", "de"):
        await file.close()
        raise HTTPException(
            status_code=422,
            detail="Unsupported language"
        )
    
    temp_path = None
    output_dir = None
    if mode not in ("keywords", "ai"):
      await file.close()
      raise HTTPException(
        status_code=422,
        detail="Mode must be 'keywords' or 'ai'"
    )

    ai_client = None 
    
    
    if mode == "ai":
      ai_client = get_ai_client()

      if ai_client is None:
         await file.close()
         raise HTTPException(
         status_code=503,
         detail="AI mode is not configured yet"
    )

    if not safe_upload_name(file.filename) or not file.filename.lower().endswith(".mp4"):
        await file.close()
        raise HTTPException(
            status_code=400,
            detail="Only MP4 files are accepted"
        )

    if file.content_type not in ("video/mp4", "application/octet-stream"):
        await file.close()
        raise HTTPException(
            status_code=400,
            detail="Invalid video content type"
        )


    try:
        # 1. Save uploaded video
        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=".mp4"
        ) as temp_file:
            temp_path = temp_file.name
            total_size = 0

            while chunk := await file.read(1024 * 1024):
                total_size += len(chunk)

                if total_size > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="Video exceeds the allowed size"
                    )
        
                temp_file.write(chunk)


                
        if not validate_video(temp_path):
            raise HTTPException(
                status_code=400,
                detail="Invalid or corrupted video file"
            )
 
                

        report('transcribing', 15)
        # 2. Transcribe video
        job = _job_context.get()
        if job is not None:
            transcription = transcribe_fast(temp_path, None if language == 'auto' else language, _jobs[job]['quality'])
        else:
            transcription = (
            transcribe_audio(temp_path)
            if language == "auto"
            else transcribe_audio(temp_path, language=language)
            

        )

        report("ranking", 55)
        # 3. Generate time windows
        windows = time_based_windows(
            transcription["segments"],
            min_duration=10,
            max_duration=60
        )

        # 4. Select best clips
        clips = select_video_clips(
            windows,
            mode=mode,
            client=ai_client,
            top_n=5
        )

        
        exported_clips = []

        job_id = _job_context.get() or uuid4().hex
        output_dir = Path("exports") / job_id
        output_dir.mkdir(parents=True, exist_ok=True)

        report("exporting", 65, 0, len(clips))
        # Export clips with subtitles
        for index, clip in enumerate(clips, start=1):

            vertical_path = str(
                output_dir / f"vertical_clip_{index}.mp4"
            )

            export_vertical_clip(
                video_path=temp_path,
                start=clip["start"],
                end=clip["end"],
                output_path=vertical_path,
                crop_mode=crop_mode, resolution=resolution
            )

            clip_segments = get_clip_segments(
                transcription["segments"],
                clip["start"],
                clip["end"]
            )

            subtitle_path = str(
                output_dir / f"clip_{index}.srt"
            )

            generate_srt(
                clip_segments,
                subtitle_path
            )

            final_path = str(
                output_dir / f"final_clip_{index}.mp4"
            )

            if clip_segments and any(c['text'].strip() for c in clip_segments):
                add_subtitles(video_path=vertical_path, subtitle_path=subtitle_path, output_path=final_path)
            else:
                shutil.copyfile(vertical_path, final_path)

            exported_clips.append({
                **clip,
                "file": final_path,
                "editor_url": f"/editor/{job_id}/{index}/source",
                "captions": clip_segments,
                "clip_index": index,
                "download_url": (
                    f"/download/{job_id}/{Path(final_path).name}"
                )
            })

            # Clean intermediate files

            if os.path.exists(subtitle_path):
                os.remove(subtitle_path)


            report("exporting", 65 + round(34 * index / len(clips)), index, len(clips))

        # 6. Return results
        return {
            "job_id": job_id,
            "transcription": transcription,
            "clips": exported_clips
        }

    except subprocess.CalledProcessError as error:
        if output_dir is not None:
            shutil.rmtree(output_dir, ignore_errors=True)

        print(f"FFmpeg error: {error}")

        raise HTTPException(
            status_code=500,
            detail="Video processing failed during FFmpeg execution"
        ) from error

    except InternalServerError:
        if output_dir is not None:
            shutil.rmtree(output_dir, ignore_errors=True)

        raise HTTPException(
            status_code=503,
            detail="AI provider temporarily unavailable"
        )

    except RateLimitError as e:
        if output_dir is not None:
            shutil.rmtree(output_dir, ignore_errors=True)

        error_code = None

        if isinstance(e.body, dict):
            error_code = e.body.get("code")

            if error_code is None:
                error_code = e.body.get("error", {}).get("code")

        if error_code == "insufficient_quota":
            raise HTTPException(
                status_code=503,
                detail="AI service temporarily unavailable"
            )

        raise HTTPException(
            status_code=429,
            detail="AI rate limit exceeded"
        )

    except Exception as error:
        if output_dir is not None:
            shutil.rmtree(output_dir, ignore_errors=True)

        if isinstance(error, HTTPException):
            raise

        print(f"Processing error: {error}")

        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred during video processing"
        ) from error


    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

        await file.close()


def select_video_clips(
    windows,
    mode="keywords",
    client=None,
    top_n=5
):
    if mode == "keywords":
        return build_clips(
            windows,
            min_duration=10,
            max_duration=60,
            top_n=top_n
        )

    if mode == "ai":
        if client is None:
            raise ValueError(
                "AI mode requires an LLM client"
            )

        return build_ai_clips(
            windows,
            client=client,
            min_duration=10,
            max_duration=60,
            top_n=top_n
        )

    raise ValueError(
        f"Unsupported selection mode: {mode}"
    )


EXPORT_DIR = Path("exports").resolve()



@app.get("/download/{job_id}/{filename}")
def download_clip(job_id: str, filename: str, user: str = Depends(media_user), store=Depends(get_store)):

    if not (
        len(job_id) == 32
        and all(c in "0123456789abcdef" for c in job_id)
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid job ID"
        )

    if filename not in {
        f"final_clip_{i}.mp4" for i in range(1, 6)
    }:
        raise HTTPException(
            status_code=400,
            detail="Invalid filename"
        )

    require_job(store, user, job_id)
    file_path = private_path(EXPORT_DIR, job_id, filename)

    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="File not found"
        )

    return FileResponse(
        path=file_path,
        media_type="video/mp4",
        filename=filename,
        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"},
    )

def get_ai_client():
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        return None

    return create_llm_client(api_key)


from editor_api import router as editor_router
from account_api import router as account_router

app.include_router(editor_router)
app.include_router(account_router)


@app.post('/jobs', status_code=202)
async def create_job(file: UploadFile = File(...), mode: str = Form('keywords'), language: str = Form('auto'), quality: str = Form('fast'), crop_mode: str = Form('center'), resolution: str = Form('original'), user: str = Depends(current_user), store=Depends(get_store)):
    limited_work(user)
    if resolution not in ("original","1280","1920","2560","3840") or crop_mode not in ('center','smart','tracking') or quality not in ('fast', 'quality') or mode not in ('keywords', 'ai') or language not in ('auto','en','fr','es','ar','de'):
        await file.close()
        raise HTTPException(422, 'Invalid processing settings')
    if not safe_upload_name(file.filename) or not file.filename.lower().endswith('.mp4') or file.content_type not in ('video/mp4','application/octet-stream'):
        await file.close()
        raise HTTPException(400, 'Only MP4 files are accepted')
    job = uuid4().hex
    with _jobs_lock:
        if sum(x['status'] in ('queued','running') for x in _jobs.values()) >= 3:
            raise HTTPException(429, 'Processing queue is full')
        # Keep bounded in-memory history; exported files are unaffected.
        for key in list(_jobs):
            if len(_jobs) < 50: break
            if _jobs[key]['status'] in ('completed','failed','cancelled') and not _jobs[key].get('_worker_pending'): del _jobs[key]
        _jobs[job] = dict(status='queued', stage='uploading', progress=5, quality=quality, _worker_pending=True, timings={}, _stage_start=monotonic(), eta_seconds=None, completed=0, total=0)
    path = None
    registered = False
    try:
        await run_in_threadpool(store.create, user, job)
        registered = True
        with tempfile.NamedTemporaryFile(delete=False, suffix='.mp4') as f:
            path = f.name
            size = 0
            while chunk := await file.read(1024*1024):
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE: raise HTTPException(413, 'Video exceeds the allowed size')
                f.write(chunk)
        filename = file.filename
        headers = file.headers
        def run():
            token = _job_context.set(job)
            try:
                if not start_job(job):
                    return
                report('validating', 10)
                with open(path, 'rb') as source:
                    upload = UploadFile(source, filename=filename, headers=headers)
                    result = asyncio.run(process_video(upload, mode, language, crop_mode, resolution))
                finalize_job(job)
                store.complete(user, job, filename, result)
                report('completed', 100)
                with _jobs_lock: _jobs[job].update(status='completed', result=result)
            except Exception as exc:
                fail_job(job, exc, 'Processing failed')
            finally:
                Path(path).unlink(missing_ok=True)
                _job_context.reset(token)
                with _jobs_lock: _jobs[job]['_worker_pending'] = False
        with _jobs_lock:
            _jobs[job].update(stage='queued', _stage_start=monotonic())
        _executor.submit(run)
    except Exception:
        if path: Path(path).unlink(missing_ok=True)
        with _jobs_lock: _jobs.pop(job, None)
        if registered:
            await run_in_threadpool(store.remove_unsubmitted, user, job)
        raise
    finally:
        await file.close()
    return {'job_id':job}

@app.post('/jobs/{job_id}/cancel')
def cancel_job(job_id: str, user: str = Depends(current_user), store=Depends(get_store)):
    require_job(store, user, job_id)
    with _jobs_lock:
        state = _jobs.get(job_id)
        if state is None or state.get("_finishing") or state["status"] in {"completed", "failed"}:
            raise HTTPException(409, "This job can no longer be cancelled")
        if state["status"] == "queued":
            state.update(status="cancelled", stage="cancelled", eta_seconds=None)
        elif state["status"] == "running":
            state.update(_cancel_requested=True, stage="cancelling", eta_seconds=None)
        return {"status": "cancelled" if state["status"] == "cancelled" else "cancelling"}


@app.get('/jobs/{job_id}')
def job_status(job_id: str, response: Response, user: str = Depends(current_user), store=Depends(get_store)):
    response.headers["Cache-Control"] = "private, no-store"
    require_job(store, user, job_id)
    with _jobs_lock:
        if job_id in _jobs:
            state = _jobs[job_id]
            return {k: v.copy() if k == 'timings' else v for k, v in state.items() if not k.startswith('_')}
    result = store.completed(user, job_id)
    if result is None:
        raise HTTPException(404, 'Job not found; server may have restarted')
    return {"status": "completed", "stage": "completed", "progress": 100, "result": result}


@app.post('/jobs/url', status_code=202)
def create_url_job(url: str = Form(...), mode: str = Form('keywords'), language: str = Form('auto'), quality: str = Form('fast'), crop_mode: str = Form('center'), resolution: str = Form('original'), user: str = Depends(current_user), store=Depends(get_store)):
    limited_work(user)
    from url_import import youtube_url, download_video
    from starlette.datastructures import Headers
    try:
        url = youtube_url(url)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if resolution not in ("original","1280","1920","2560","3840") or crop_mode not in ('center','smart','tracking') or quality not in ('fast','quality') or mode not in ('keywords','ai') or language not in ('auto','en','fr','es','ar','de'):
        raise HTTPException(422, 'Invalid processing settings')
    job = uuid4().hex
    with _jobs_lock:
        if sum(x['status'] in ('queued','running') for x in _jobs.values()) >= 3:
            raise HTTPException(429, 'Processing queue is full')
        for key in list(_jobs):
            if len(_jobs) < 50: break
            if _jobs[key]['status'] in ('completed','failed','cancelled') and not _jobs[key].get('_worker_pending'): del _jobs[key]
        _jobs[job] = dict(status='queued', stage='queued', progress=0, quality=quality, _worker_pending=True, timings={}, _stage_start=monotonic(), eta_seconds=None, completed=0, total=0)
    def run():
        token = _job_context.set(job)
        try:
            if not start_job(job):
                return
            report('downloading', 0)
            with tempfile.TemporaryDirectory() as directory:
                path, title = download_video(url, directory, lambda n: report('downloading', n), MAX_UPLOAD_SIZE)
                report('validating', 10)
                with path.open('rb') as source:
                    upload = UploadFile(source, filename='source.mp4', headers=Headers({'content-type':'video/mp4'}))
                    result = asyncio.run(process_video(upload, mode, language, crop_mode, resolution))
                result['source_title'] = title
            finalize_job(job)
            store.complete(user, job, title, result)
            report('completed', 100)
            with _jobs_lock: _jobs[job].update(status='completed', result=result)
        except Exception as exc:
            fail_job(job, exc, 'URL import or processing failed. Check that the video is public, available and compatible.')
        finally:
            _job_context.reset(token)
            with _jobs_lock: _jobs[job]['_worker_pending'] = False
    registered = False
    try:
        store.create(user, job)
        registered = True
        _executor.submit(run)
    except Exception:
        with _jobs_lock:
            _jobs.pop(job, None)
        if registered:
            store.remove_unsubmitted(user, job)
        raise
    return {'job_id':job}
