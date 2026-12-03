import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from conftest import OWNER

import api
import editor_api
import url_import
import video_engine


JOB_ID = "0123456789abcdef0123456789abcdef"
EXPORT_TOKEN = "fedcba9876543210fedcba9876543210"
VIDEO_ID = "dQw4w9WgXcQ"
CONTRACT_DIR = Path(__file__).resolve().parents[1] / "docs" / "api"


@pytest.fixture
def client(auth_setup):
    with TestClient(api.app, headers=auth_setup.headers()) as test_client:
        yield test_client


@pytest.fixture
def responses():
    return json.loads((CONTRACT_DIR / "responses.json").read_text(encoding="utf-8"))


@pytest.fixture
def jobs(monkeypatch, tmp_path):
    pending = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(api, "_jobs", {})
    monkeypatch.setattr(api, "_executor", SimpleNamespace(submit=pending.append))
    monkeypatch.setattr(api, "uuid4", lambda: SimpleNamespace(hex=JOB_ID))
    monkeypatch.setattr(api, "monotonic", lambda: 10.0)
    return pending


@pytest.fixture
def media_pipeline(monkeypatch):
    segment = {"start": 2.0, "end": 4.0, "text": "A sample caption."}
    transcription = Mock(return_value={
        "status": "completed", "language": "en", "text": segment["text"],
        "segments": [segment], "device": "cpu", "beam_size": 5,
    })
    clip = {**segment, "duration": 2.0, "score": 8, "word_count": 3}

    def export(video_path, start, end, output_path, crop_mode, resolution):
        assert Path(video_path).read_bytes() == b"test video"
        Path(output_path).write_bytes(b"vertical video")

    def add_subtitles(video_path, subtitle_path, output_path):
        assert Path(video_path).exists()
        assert "A sample caption." in Path(subtitle_path).read_text(encoding="utf-8")
        Path(output_path).write_bytes(b"captioned video")

    export_clip = Mock(side_effect=export)
    monkeypatch.setattr(api, "validate_video", lambda path: True)
    monkeypatch.setattr(api, "transcribe_fast", transcription)
    monkeypatch.setattr(api, "select_video_clips", lambda *args, **kwargs: [clip])
    monkeypatch.setattr(api, "export_vertical_clip", export_clip)
    monkeypatch.setattr(api, "add_subtitles", add_subtitles)
    return transcription, export_clip


def test_openapi_contract(client):
    schema = json.loads((CONTRACT_DIR / "openapi.json").read_text(encoding="utf-8"))
    assert client.get("/openapi.json").json() == schema


def test_file_job_lifecycle(client, jobs, media_pipeline, responses, monkeypatch):
    exporting = []
    report = api.report

    def capture_progress(stage, progress, completed=0, total=0):
        report(stage, progress, completed, total)
        if stage == "exporting" and completed:
            exporting.append(client.get(f"/jobs/{JOB_ID}").json())

    monkeypatch.setattr(api, "report", capture_progress)
    response = client.post(
        "/jobs",
        files={"file": ("sample.mp4", b"test video", "video/mp4")},
        data={"mode": "keywords", "language": "en", "quality": "quality",
              "crop_mode": "tracking", "resolution": "3840"},
    )
    assert response.status_code == 202
    assert response.json() == responses["job_accepted"]
    path = f"/jobs/{JOB_ID}"
    assert client.get(path).json() == responses["job_queued"]

    assert len(jobs) == 1
    jobs.pop()()
    completed = client.get(path)
    assert completed.status_code == 200
    payload = completed.json()
    clip = payload["result"]["clips"][0]
    clip["file"] = Path(clip["file"]).as_posix()
    assert payload == responses["job_completed"]
    assert exporting == [responses["job_exporting"]]
    transcription, export = media_pipeline
    assert transcription.call_args.args[1:] == ("en", "quality")
    assert export.call_args.kwargs["crop_mode"] == "tracking"
    assert export.call_args.kwargs["resolution"] == "3840"


@pytest.mark.parametrize("route", ["/jobs", "/jobs/url"])
def test_job_rejects_unsupported_resolution(client, jobs, route, responses):
    upload = {"files": {"file": ("sample.mp4", b"test video", "video/mp4")}} if route == "/jobs" else {}
    response = client.post(route, data={"url": f"https://youtu.be/{VIDEO_ID}", "resolution": "1080"}, **upload)
    assert response.status_code == 422
    assert response.json() == responses["invalid_settings"]
    assert jobs == []
    assert api._jobs == {}


@pytest.mark.parametrize("url", [
    "https://example.com/video",
    f"http://youtu.be/{VIDEO_ID}",
    "https://www.youtube.com/playlist?list=example",
    "https://youtu.be/too-short",
])
def test_url_validation_precedes_downloading(client, jobs, monkeypatch, url):
    download = Mock()
    monkeypatch.setattr(url_import, "download_video", download)
    response = client.post("/jobs/url", data={"url": url})
    assert response.status_code == 422
    assert jobs == []
    download.assert_not_called()


def test_youtube_job_normalizes_url_and_returns_title(client, jobs, media_pipeline, monkeypatch, responses):
    def download(url, directory, progress, limit):
        assert url == f"https://www.youtube.com/watch?v={VIDEO_ID}"
        assert limit == api.MAX_UPLOAD_SIZE
        progress(8)
        source = Path(directory) / "source.mp4"
        source.write_bytes(b"test video")
        return source, "Example video"

    monkeypatch.setattr(url_import, "download_video", download)
    response = client.post("/jobs/url", data={"url": f"https://youtu.be/{VIDEO_ID}?feature=share", "quality": "quality"})
    assert response.status_code == 202
    assert response.json() == responses["job_accepted"]
    assert len(jobs) == 1
    jobs.pop()()
    payload = client.get(f"/jobs/{JOB_ID}").json()
    clip = payload["result"]["clips"][0]
    clip["file"] = Path(clip["file"]).as_posix()
    assert payload == responses["url_job_completed"]


def test_failed_and_missing_job_status(client, jobs, monkeypatch, responses):
    def fail(*args):
        raise HTTPException(400, "Invalid or corrupted video file")

    monkeypatch.setattr(api, "process_video", fail)
    response = client.post("/jobs", files={"file": ("sample.mp4", b"bad", "video/mp4")})
    assert response.status_code == 202
    jobs.pop()()
    assert client.get(f"/jobs/{JOB_ID}").json() == responses["job_failed"]
    response = client.get("/jobs/unknown")
    assert response.status_code == 404
    assert response.json() == responses["job_missing"]


@pytest.mark.parametrize(("resolution", "expected"), [
    ("1280", (720, 1280)), ("1920", (1080, 1920)),
    ("2560", (1440, 2560)), ("3840", (2160, 3840)),
])
def test_presets_use_vertical_resolution(monkeypatch, tmp_path, resolution, expected):
    probe = Mock()
    monkeypatch.setattr(video_engine.subprocess, "check_output", probe)
    assert video_engine.output_dimensions(tmp_path / "source.mp4", resolution) == expected
    probe.assert_not_called()


def test_original_resolution_uses_source_dimensions(monkeypatch, tmp_path):
    monkeypatch.setattr(video_engine.subprocess, "check_output", lambda *args, **kwargs: json.dumps({
        "streams": [{"width": 1080, "height": 1920, "side_data_list": [{"rotation": 90}]}],
    }).encode())
    assert video_engine.output_dimensions(tmp_path / "source.mp4", "original") == (594, 1056)


@pytest.fixture
def editor_source(tmp_path, monkeypatch, auth_setup):
    auth_setup.store.create(OWNER, JOB_ID)
    monkeypatch.setattr(editor_api, "ROOT", tmp_path)
    monkeypatch.setattr(editor_api, "uuid4", lambda: SimpleNamespace(hex=EXPORT_TOKEN))
    job_dir = tmp_path / JOB_ID
    job_dir.mkdir()
    (job_dir / "vertical_clip_1.mp4").write_bytes(b"source")
    return job_dir


def test_editor_render_and_download(client, editor_source, monkeypatch, responses):
    probe = Mock(return_value=b"4.0")
    monkeypatch.setattr(editor_api.subprocess, "check_output", probe)

    def ffmpeg(command, *, cwd, check, timeout, capture_output):
        assert cwd == editor_source
        assert check and capture_output and timeout == 1800
        assert command[command.index("-ss") + 1] == "0.5"
        assert command[command.index("-t") + 1] == "2.0"
        ass = cwd / command[command.index("-vf") + 1].removeprefix("ass=")
        assert "Example" in ass.read_text(encoding="utf-8")
        (cwd / command[-1]).write_bytes(b"rendered")

    render = Mock(side_effect=ffmpeg)
    monkeypatch.setattr(editor_api.subprocess, "run", render)
    base = f"/editor/{JOB_ID}/1"
    assert client.get(f"{base}/source").content == b"source"
    edit = {
        "start": 0.5, "end": 2.5,
        "captions": [{"start": 1.0, "end": 2.0, "text": "Example"}],
        "color": "#ffffff", "size": 20, "position": "bottom", "animation": "karaoke",
    }
    rejected = client.post(f"{base}/render", json={**edit, "end": 0.75})
    assert rejected.status_code == 422
    assert rejected.json() == responses["editor_invalid_trim"]
    render.assert_not_called()
    response = client.post(f"{base}/render", json=edit)
    assert response.status_code == 200
    assert response.json() == responses["editor_rendered"]
    render.assert_called_once()
    assert list(editor_source.glob("*.ass")) == []
    downloaded = client.get(response.json()["download_url"])
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "video/mp4"
    assert downloaded.content == b"rendered"
    assert client.get(f"{base}/export/not-a-token").status_code == 400
    assert client.get(f"/editor/{JOB_ID}/6/source").status_code == 400


@pytest.mark.parametrize(("job", "filename", "status", "reason"), [
    ("invalid-job", "final_clip_1.mp4", 400, "Invalid job ID"),
    (JOB_ID, "vertical_clip_1.mp4", 400, "Invalid filename"),
    (JOB_ID, "final_clip_6.mp4", 400, "Invalid filename"),
    (JOB_ID, "final_clip_2.mp4", 404, "File not found"),
])
def test_download_validation(client, monkeypatch, tmp_path, job, filename, status, reason, auth_setup):
    auth_setup.store.create(OWNER, JOB_ID)
    monkeypatch.setattr(api, "EXPORT_DIR", tmp_path)
    response = client.get(f"/download/{job}/{filename}")
    assert response.status_code == status
    assert response.json() == {"detail": reason}


def test_download_approved_file(client, monkeypatch, tmp_path, auth_setup):
    auth_setup.store.create(OWNER, JOB_ID)
    monkeypatch.setattr(api, "EXPORT_DIR", tmp_path)
    directory = tmp_path / JOB_ID
    directory.mkdir()
    (directory / "final_clip_1.mp4").write_bytes(b"export")
    response = client.get(f"/download/{JOB_ID}/final_clip_1.mp4")
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.content == b"export"



def test_cancel_queued_job_requires_ownership(client, jobs, auth_setup, monkeypatch):
    from conftest import OTHER

    assert client.post("/jobs/url", data={"url": f"https://youtu.be/{VIDEO_ID}"}).status_code == 202
    path = f"/jobs/{JOB_ID}/cancel"
    assert client.post(path, headers=auth_setup.headers(OTHER)).status_code == 404
    assert client.post(path).json() == {"status": "cancelled"}
    assert client.post(path).json() == {"status": "cancelled"}
    monkeypatch.setattr(url_import, "download_video", Mock(side_effect=AssertionError("Cancelled job ran")))
    jobs.pop()()
    url_import.download_video.assert_not_called()
    assert client.get(f"/jobs/{JOB_ID}").json()["status"] == "cancelled"
    assert auth_setup.store.completed(OWNER, JOB_ID) is None


def test_running_job_cancels_at_checkpoint(client, jobs, auth_setup, monkeypatch):
    def download(url, directory, progress, limit):
        result = client.post(f"/jobs/{JOB_ID}/cancel")
        assert result.json() == {"status": "cancelling"}
        progress(10)
        pytest.fail("Processing continued past the cancellation checkpoint")

    monkeypatch.setattr(url_import, "download_video", download)
    assert client.post("/jobs/url", data={"url": f"https://youtu.be/{VIDEO_ID}"}).status_code == 202
    jobs.pop()()
    assert client.get(f"/jobs/{JOB_ID}").json()["status"] == "cancelled"
    assert auth_setup.store.completed(OWNER, JOB_ID) is None


def test_plan_only_trusts_signed_app_metadata(client, auth_setup):
    assert client.get("/account/plan").json() == {"plan": "free"}
    user_metadata = auth_setup.headers(user_metadata={"optivia_plan": "pro"})
    assert client.get("/account/plan", headers=user_metadata).json() == {"plan": "free"}
    app_metadata = auth_setup.headers(app_metadata={"optivia_plan": "pro"})
    assert client.get("/account/plan", headers=app_metadata).json() == {"plan": "pro"}
