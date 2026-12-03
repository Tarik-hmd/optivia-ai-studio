from pathlib import Path
import re
import subprocess
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from animated_captions import generate_ass
from ownership import get_store, require_job
from security import current_user, limited_work, media_user, private_path

MEDIA_HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}

router = APIRouter()
ROOT = Path("exports").resolve()

class Word(BaseModel):
    start: float = Field(ge=0, le=60)
    end: float = Field(gt=0, le=60)
    text: str = Field(max_length=1000)

class Caption(BaseModel):
    start: float = Field(ge=0, le=60)
    end: float = Field(gt=0, le=60)
    text: str = Field(max_length=1000)

    words: list[Word] = Field(default_factory=list, max_length=1000)

class Edit(BaseModel):
    start: float = Field(ge=0, le=60)
    end: float = Field(gt=0, le=60)
    captions: list[Caption] = Field(max_length=300)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    size: int = Field(ge=12, le=32)
    position: str = Field(pattern=r"^(top|middle|bottom)$")
    bold: bool = False
    animation: str = Field(default="none", pattern=r"^(none|karaoke|pop|bounce)$")
    accent: str = Field(default="#facc15", pattern=r"^#[0-9a-fA-F]{6}$")

def source(job, index, user, store):
    if not re.fullmatch(r"[0-9a-f]{32}", job) or not 1 <= index <= 5:
        raise HTTPException(400, "Invalid clip")
    require_job(store, user, job)
    path = private_path(ROOT, job, f"vertical_clip_{index}.mp4")
    if not path.is_file():
        raise HTTPException(404, "Editable source unavailable; regenerate the project")
    return path

@router.get("/editor/{job}/{index}/source")
def preview(job: str, index: int, user: str = Depends(media_user), store=Depends(get_store)):
    return FileResponse(source(job, index, user, store), media_type="video/mp4", headers=MEDIA_HEADERS)

@router.post("/editor/{job}/{index}/render")
def render(job: str, index: int, edit: Edit, user: str = Depends(current_user), store=Depends(get_store)):
    limited_work(user)
    path = source(job, index, user, store)
    if edit.end - edit.start < 0.5:
        raise HTTPException(422, "Select at least 0.5 seconds")
    token = uuid4().hex
    work = path.parent
    sub = work / f"edit_{token}.ass"
    out = work / f"edit_{token}.mp4"
    try:
        duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], timeout=30))
        if edit.end > duration + 0.15:
            raise HTTPException(422, "Trim exceeds source duration")
        segments = []
        for c in edit.captions:
            if c.end <= c.start:
                raise HTTPException(422, "Invalid caption timing")
            if any(w.end <= w.start or w.start < c.start-0.02 or w.end > c.end+0.02 for w in c.words):
                raise HTTPException(422, "Invalid word timing")
            if c.end > edit.start and c.start < edit.end and c.text.strip():
                segments.append(c.model_dump())
        cmd = ["ffmpeg", "-nostdin", "-y", "-ss", str(edit.start), "-protocol_whitelist", "file", "-i", path.name, "-t", str(edit.end-edit.start)]
        if segments:
            generate_ass(segments, sub, edit)
            cmd += ["-vf", f"ass={sub.name}"]
        cmd += ["-c:v","libx264","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart",out.name]
        subprocess.run(cmd, cwd=work, check=True, timeout=1800, capture_output=True)
    except (subprocess.SubprocessError, ValueError, OSError):
        out.unlink(missing_ok=True)
        raise HTTPException(500, "Video rendering failed")
    finally:
        sub.unlink(missing_ok=True)
    try:
        store.add_export(user, job, index, token)
    except HTTPException:
        out.unlink(missing_ok=True)
        raise
    return {"download_url": f"/editor/{job}/{index}/export/{token}"}

@router.get("/editor/{job}/{index}/export/{token}")
def download(job: str, index: int, token: str, user: str = Depends(media_user), store=Depends(get_store)):
    path = source(job, index, user, store)
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise HTTPException(400, "Invalid export")
    out = private_path(ROOT, job, f"edit_{token}.mp4")
    if not store.owns_export(user, job, index, token) or not out.is_file():
        raise HTTPException(404, "Export not found")
    return FileResponse(out, media_type="video/mp4", filename="optivia-edited.mp4", headers=MEDIA_HEADERS)
