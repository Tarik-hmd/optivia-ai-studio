from time import time

import pytest
from fastapi.testclient import TestClient

import api
import editor_api
import security
import url_import
from conftest import OTHER, OWNER

JOB = "a" * 32
EXPORT = "b" * 32
CLIP = f"/download/{JOB}/final_clip_1.mp4"
SOURCE = f"/editor/{JOB}/1/source"
EDIT = f"/editor/{JOB}/1/export/{EXPORT}"


@pytest.fixture
def client(auth_setup):
    with TestClient(api.app) as test_client:
        yield test_client


@pytest.fixture
def owned_resources(auth_setup, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "_jobs", {})
    monkeypatch.setattr(api, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(editor_api, "ROOT", tmp_path)
    store = auth_setup.store
    store.create(OWNER, JOB)
    store.complete(OWNER, JOB, "Owned project", {"job_id": JOB, "clips": []})
    store.add_export(OWNER, JOB, 1, EXPORT)
    directory = tmp_path / JOB
    directory.mkdir()
    for name in ("vertical_clip_1.mp4", "final_clip_1.mp4", f"edit_{EXPORT}.mp4"):
        (directory / name).write_bytes(b"0123456789")


@pytest.mark.parametrize(("method", "path", "payload"), [
    ("GET", "/projects", {}),
    ("GET", f"/jobs/{JOB}", {}),
    ("GET", CLIP, {}),
    ("GET", SOURCE, {}),
    ("GET", EDIT, {}),
    ("POST", "/jobs", {"files": {"file": ("sample.mp4", b"video", "video/mp4")}}),
    ("POST", "/jobs/url", {"data": {"url": "https://youtu.be/dQw4w9WgXcQ"}}),
    ("POST", "/media/ticket", {"json": {"path": SOURCE}}),
    ("GET", "/account/profile", {}),
])
def test_requires_authentication(client, method, path, payload):
    response = client.request(method, path, **payload)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("claims", [
    {"iss": "https://other.invalid/auth/v1"},
    {"aud": "anon"},
    {"role": "service_role"},
    {"is_anonymous": True},
    {"sub": "not-a-user"},
    {"exp": 1},
])
def test_rejects_invalid_jwt_claims(client, auth_setup, claims):
    assert client.get("/projects", headers=auth_setup.headers(**claims)).status_code == 401


def test_rejects_invalid_jwt_signature(client, auth_setup):
    token = auth_setup.headers()["Authorization"]
    header, body, signature = token.split(".")
    changed = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert client.get("/projects", headers={"Authorization": ".".join((header, body, changed))}).status_code == 401


def test_user_owns_jobs_and_projects(client, auth_setup, owned_resources):
    owner = auth_setup.headers()
    other = auth_setup.headers(OTHER)
    assert client.get("/projects", headers=other).json() == []
    assert client.get(f"/jobs/{JOB}", headers=other).status_code == 404
    assert client.delete(f"/projects/{JOB}", headers=other).status_code == 404
    assert client.get("/projects", headers=owner).json()[0]["name"] == "Owned project"
    assert client.get(f"/jobs/{JOB}", headers=owner).json()["status"] == "completed"
    assert client.delete(f"/projects/{JOB}", headers=owner).status_code == 204
    assert client.get("/projects", headers=owner).json() == []


@pytest.mark.parametrize("path", [CLIP, SOURCE, EDIT])
def test_private_media_ticket_is_scoped_and_supports_ranges(client, auth_setup, owned_resources, path):
    owner = auth_setup.headers()
    other = auth_setup.headers(OTHER)
    assert client.get(path, headers=other).status_code == 404
    assert client.post("/media/ticket", headers=other, json={"path": path}).status_code == 404
    ticket = client.post("/media/ticket", headers=owner, json={"path": path})
    assert ticket.status_code == 200
    assert ticket.headers["Cache-Control"] == "private, no-store"
    url = ticket.json()["url"]
    result = client.get(url, headers={"Range": "bytes=0-3"})
    assert result.status_code == 206
    assert result.content == b"0123"
    assert result.headers["Cache-Control"] == "private, no-store"
    other_path = CLIP if path != CLIP else SOURCE
    assert client.get(other_path, params={"ticket": url.split("ticket=")[1]}).status_code == 401


def test_expired_media_ticket(client, auth_setup, owned_resources, monkeypatch):
    monkeypatch.setattr(security, "time", lambda: time() - security.MEDIA_TTL - 10)
    response = client.post("/media/ticket", headers=auth_setup.headers(), json={"path": SOURCE})
    assert response.status_code == 200
    assert client.get(response.json()["url"]).status_code == 401


def test_other_user_cannot_render(client, auth_setup, owned_resources, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Cross-account render reached media processing")

    monkeypatch.setattr(editor_api.subprocess, "check_output", unexpected)
    edit = {"start": 0, "end": 1, "captions": [], "color": "#ffffff", "size": 20, "position": "bottom"}
    response = client.post(f"/editor/{JOB}/1/render", json=edit, headers=auth_setup.headers(OTHER))
    assert response.status_code == 404


def test_profile_ignores_client_identity(client, auth_setup):
    owner = auth_setup.headers()
    other = auth_setup.headers(OTHER)
    assert client.patch("/account/profile", headers=owner, json={"display_name": "Name", "user_id": OTHER}).status_code == 422
    assert client.patch("/account/profile", headers=owner, json={"display_name": " Name "}).json() == {"display_name": "Name"}
    assert client.get("/account/profile", headers=other).json() == {"display_name": ""}


def test_upload_byte_limit_releases_registration(client, auth_setup, monkeypatch):
    monkeypatch.setattr(api, "_jobs", {})
    monkeypatch.setattr(api, "MAX_UPLOAD_SIZE", 4)
    response = client.post("/jobs", headers=auth_setup.headers(),
                           files={"file": ("sample.mp4", b"too large", "video/mp4")})
    assert response.status_code == 413
    assert api._jobs == {}
    assert auth_setup.store.jobs == {}


def test_audio_byte_limit_and_signature(client, auth_setup, monkeypatch):
    monkeypatch.setattr(api, "AUDIO_LIMIT", 4)
    headers = auth_setup.headers()
    assert client.post("/upload", headers=headers, files={"file": ("sample.mp3", b"ID3test", "audio/mpeg")}).status_code == 413
    assert client.post("/upload", headers=headers, files={"file": ("sample.mp3", b"fake", "audio/mpeg")}).status_code == 400


def test_request_body_cap_for_chunked_input(client, auth_setup, monkeypatch):
    monkeypatch.setattr(security, "JSON_LIMIT", 16)
    response = client.post("/analyze", headers=auth_setup.headers(),
                           content=iter([b'{"text": "', b"a" * 20, b'"}']))
    assert response.status_code == 413
    assert "content-length" not in response.request.headers


def test_legacy_and_invalid_paths_are_rejected(client, auth_setup, monkeypatch):
    monkeypatch.setattr(api, "transcribe_audio", lambda *_: pytest.fail("Legacy path reached transcription"))
    headers = auth_setup.headers()
    assert client.post("/transcribe", params={"file_path": "outside-ingest.mp3"}, headers=headers).status_code == 410
    assert client.post("/media/ticket", json={"path": f"/download/{JOB}/../final_clip_1.mp4"}, headers=headers).status_code == 400
    assert client.post("/jobs", headers=headers, files={"file": ("../clip.mp4", b"video", "video/mp4")}).status_code == 400


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(security, "RATE_LIMIT", 1)
    # A fresh limiter isolates the first request from previous clients.
    monkeypatch.setattr(api.app, "middleware_stack", None)
    assert client.get("/health").status_code == 200
    denied = client.get("/health")
    assert denied.status_code == 429
    assert denied.headers["Retry-After"] == "60"


def test_expensive_work_rate_is_per_account(client, auth_setup, monkeypatch):
    monkeypatch.setattr(security, "WORK_RATE", 1)
    body = {"text": "A transcript for analysis."}
    assert client.post("/analyze", json=body, headers=auth_setup.headers()).status_code == 200
    assert client.post("/analyze", json=body, headers=auth_setup.headers()).status_code == 429
    assert client.post("/analyze", json=body, headers=auth_setup.headers(OTHER)).status_code == 200


def test_cors_preflight_is_restricted(client):
    requested = {"Access-Control-Request-Method": "GET",
                 "Access-Control-Request-Headers": "authorization"}
    allowed = client.options("/projects", headers={**requested, "Origin": api.origins[0]})
    rejected = client.options("/projects", headers={**requested, "Origin": "https://unlisted.invalid"})
    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == api.origins[0]
    assert rejected.status_code == 400
    assert "Access-Control-Allow-Origin" not in rejected.headers


def test_youtube_transport_requires_public_destinations(monkeypatch):
    monkeypatch.setattr(url_import, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="not public"):
        url_import.validate_youtube_destination("https://www.youtube.com/watch")
    with pytest.raises(ValueError, match="Unsupported"):
        url_import.validate_youtube_destination("https://example.invalid/video")
    monkeypatch.setattr(url_import, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443))])
    url_import.validate_youtube_destination("https://media.googlevideo.com/video")
