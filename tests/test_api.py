
from fastapi.testclient import TestClient
from api import app
import pytest
from unittest.mock import MagicMock, patch



client = TestClient(app)


@pytest.fixture(autouse=True)
def authorize_test_client(auth_setup):
    client.headers.update(auth_setup.headers())
    yield
    client.headers.pop("Authorization", None)

def test_reject_invalid_extension():
    response = client.post(
        "/process-video",
        files={
            "file": (
                "document.txt",
                b"This is not a video",
                "text/plain"
            )
        }
    )
    assert response.status_code == 400


def test_reject_fake_mp4():
    response = client.post(
        "/process-video",
        files={
            "file": (
                "fake_video.mp4",
                b"This is not a real video",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 400


def test_reject_oversized_video(monkeypatch):
    monkeypatch.setattr("api.MAX_UPLOAD_SIZE", 10)

    response = client.post(
        "/process-video",
        files={
            "file": (
                "video.mp4",
                b"This file is larger than ten bytes",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 413


def test_temp_file_cleanup(monkeypatch, tmp_path):
    import api

    created_files = []
    original_temp_file = api.tempfile.NamedTemporaryFile

    def tracked_temp_file(*args, **kwargs):
        kwargs["dir"] = tmp_path
        temp_file = original_temp_file(*args, **kwargs)
        created_files.append(temp_file.name)
        return temp_file

    monkeypatch.setattr(
        api.tempfile,
        "NamedTemporaryFile",
        tracked_temp_file
    )

    response = client.post(
        "/process-video",
        files={
            "file": (
                "fake.mp4",
                b"Invalid video content",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 400
    assert len(created_files) == 1
    assert not (tmp_path / "fake.mp4").exists()
    assert not list(tmp_path.iterdir())


def test_mock_video_validation(monkeypatch):
    import api

    def fake_validate_video(video_path):
        return False

    monkeypatch.setattr(
        api,
        "validate_video",
        fake_validate_video
    )

    response = client.post(
        "/process-video",
        files={
            "file": (
                "test.mp4",
                b"fake video content",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 400


def test_mock_transcription(monkeypatch):
    import api

    def fake_validate_video(video_path):
        return True

    def fake_transcribe_audio(audio_path):
        return {
            "segments": [
                {
                    "start": 0.0,
                    "end": 15.0,
                    "text": "The secret to success is consistency."
                },
                {
                    "start": 15.0,
                    "end": 30.0,
                    "text": "Never give up on your goals."
                }
            ]
        }

    monkeypatch.setattr(
        api, "validate_video", fake_validate_video
    )

    monkeypatch.setattr(
        api, "transcribe_audio", fake_transcribe_audio
    )

    monkeypatch.setattr(
        api, "build_clips", lambda *args, **kwargs: []
    )

    response = client.post(
        "/process-video",
        files={
            "file": (
                "test.mp4",
                b"fake video content",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data["transcription"]["segments"]) == 2
    assert data["clips"] == []


def test_mock_video_export(monkeypatch, tmp_path):
    import api

    def fake_export_vertical_clip(
        video_path, start, end, output_path
    ):
        from pathlib import Path

        Path(output_path).write_bytes(b"fake vertical video")

    monkeypatch.setattr(
        api,
        "export_vertical_clip",
        fake_export_vertical_clip
    )

    output_path = tmp_path / "vertical_clip_1.mp4"

    api.export_vertical_clip(
        video_path="input.mp4",
        start=10,
        end=30,
        output_path=str(output_path)
    )

    assert output_path.exists()
    assert output_path.read_bytes() == b"fake vertical video"


def test_full_pipeline_with_mocks(monkeypatch, tmp_path):
    import api
    from pathlib import Path

    # Isolate exported files in a temporary directory
    
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr(
        api,
        "EXPORT_DIR",
        tmp_path / "exports"
    )

    monkeypatch.setattr(
        api, "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api, "transcribe_audio",
        lambda path: {
            "segments": [
                {
                    "start": 0.0,
                    "end": 20.0,
                    "text": "The secret to success is consistency."
                }
            ]
        }
    )

    monkeypatch.setattr(
        api, "build_clips",
        lambda *args, **kwargs: [
            {
                "start": 0.0,
                "end": 20.0,
                "duration": 20.0,
                "score": 8
            }
        ]
    )

    def fake_export(video_path, start, end, output_path, crop_mode="center", resolution="original"):
        Path(output_path).parent.mkdir(
            parents=True, exist_ok=True
        )
        Path(output_path).write_bytes(b"vertical video")

    def fake_subtitles(video_path, subtitle_path, output_path):
        Path(output_path).write_bytes(b"final video")

    def fake_srt(segments, subtitle_path):
        Path(subtitle_path).write_text("fake subtitles")

    monkeypatch.setattr(api, "export_vertical_clip", fake_export)
    monkeypatch.setattr(api, "add_subtitles", fake_subtitles)
    monkeypatch.setattr(api, "generate_srt", fake_srt)

    response = client.post(
        "/process-video",
        files={
            "file": ("test.mp4", b"fake mp4", "video/mp4")
        }
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data["clips"]) == 1
    assert data["clips"][0]["score"] == 8
    assert data["clips"][0]["download_url"].endswith(
        "/final_clip_1.mp4"
    )

    download_url = data["clips"][0]["download_url"]

    download_response = client.get(download_url)

    assert download_response.status_code == 200
    assert download_response.content == b"final video"


def test_download_invalid_job_id():
    response = client.get(
        "/download/invalid-id/final_clip_1.mp4"
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid job ID"


def test_download_invalid_filename():
    valid_job_id = "a" * 32

    response = client.get(
        f"/download/{valid_job_id}/secret.mp4"
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid filename"


from unittest.mock import MagicMock, patch
from api import select_video_clips


def test_select_video_clips_ai_mode():
    windows = [
        [
            {
                "text": "This is an interesting moment",
                "start": 0,
                "end": 20
            }
        ]
    ]

    fake_client = MagicMock()

    expected_clips = [
        {
            "text": "This is an interesting moment",
            "start": 0,
            "end": 20,
            "duration": 20,
            "score": 19
        }
    ]

    with patch("api.build_ai_clips") as mock_ai:
        mock_ai.return_value = expected_clips

        result = select_video_clips(
            windows,
            mode="ai",
            client=fake_client,
            top_n=3
        )

        assert result == expected_clips

        mock_ai.assert_called_once_with(
            windows,
            client=fake_client,
            min_duration=10,
            max_duration=60,
            top_n=3
        )


import pytest


def test_select_video_clips_ai_requires_client():
    windows = [
        [
            {
                "text": "Interesting video moment",
                "start": 0,
                "end": 20
            }
        ]
    ]

    with patch("api.build_ai_clips") as mock_ai:
        with pytest.raises(
            ValueError,
            match="AI mode requires an LLM client"
        ):
            select_video_clips(
                windows,
                mode="ai",
                client=None
            )

        mock_ai.assert_not_called()


def test_process_video_rejects_invalid_mode():
    response = client.post(
        "/process-video",
        data={"mode": "unknown"},
        files={
            "file": ("video.mp4", b"fake video", "video/mp4")
        }
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Mode must be 'keywords' or 'ai'"
    )


def test_process_video_ai_not_configured():
    response = client.post(
        "/process-video",
        data={"mode": "ai"},
        files={
            "file": ("video.mp4", b"fake video", "video/mp4")
        }
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "AI mode is not configured yet"
    )

def test_get_ai_client_without_api_key(monkeypatch):
    from api import get_ai_client

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert get_ai_client() is None


def test_get_ai_client_with_api_key(monkeypatch):
    from api import get_ai_client

    fake_client = MagicMock()

    # Simulate an API key
    monkeypatch.setenv(
        "OPENAI_API_KEY",
        "sk-test-fake-key"
    )

    # Mock OpenAI client creation
    with patch("api.create_llm_client") as mock_create:
        mock_create.return_value = fake_client

        result = get_ai_client()

        assert result is fake_client

        mock_create.assert_called_once_with(
            "sk-test-fake-key"
        )


def test_process_video_ai_mode_uses_ai_client(monkeypatch):
    import api

    fake_client = MagicMock()

    monkeypatch.setattr(
        api,
        "get_ai_client",
        lambda: fake_client
    )

    monkeypatch.setattr(
        api,
        "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api,
        "transcribe_audio",
        lambda path: {
            "segments": [
                {
                    "text": "An interesting moment",
                    "start": 0,
                    "end": 20
                }
            ]
        }
    )

    with patch("api.select_video_clips") as mock_select:
        mock_select.return_value = []

        response = client.post(
            "/process-video",
            data={"mode": "ai"},
            files={
                "file": (
                    "test.mp4",
                    b"fake video",
                    "video/mp4"
                )
            }
        )

        assert response.status_code == 200

        assert response.json()["clips"] == []

        mock_select.assert_called_once()

        args, kwargs = mock_select.call_args

        assert kwargs["mode"] == "ai"
        assert kwargs["client"] is fake_client
        assert kwargs["top_n"] == 5


def test_process_video_ai_exports_selected_clip(
    monkeypatch,
    tmp_path
):
    import api
    from pathlib import Path

    monkeypatch.chdir(tmp_path)

    fake_client = MagicMock()

    monkeypatch.setattr(
        api, "get_ai_client",
        lambda: fake_client
    )

    monkeypatch.setattr(
        api, "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api, "transcribe_audio",
        lambda path: {
            "segments": [
                {
                    "text": "A powerful lesson about success",
                    "start": 0,
                    "end": 20
                }
            ]
        }
    )

    selected_clip = {
        "text": "A powerful lesson about success",
        "start": 0,
        "end": 20,
        "duration": 20,
        "score": 19
    }

    def fake_export(video_path, start, end, output_path, crop_mode="center", resolution="original"):
        Path(output_path).write_bytes(b"vertical video")

    def fake_subtitles(video_path, subtitle_path, output_path):
        Path(output_path).write_bytes(b"final video")

    def fake_srt(segments, subtitle_path):
        Path(subtitle_path).write_text("fake subtitles")

    monkeypatch.setattr(
        api, "export_vertical_clip", fake_export
    )
    monkeypatch.setattr(
        api, "add_subtitles", fake_subtitles
    )
    monkeypatch.setattr(
        api, "generate_srt", fake_srt
    )

    with patch("api.select_video_clips") as mock_select:
        mock_select.return_value = [selected_clip]

        response = client.post(
            "/process-video",
            data={"mode": "ai"},
            files={
                "file": (
                    "test.mp4",
                    b"fake video",
                    "video/mp4"
                )
            }
        )

    assert response.status_code == 200

    result = response.json()

    assert len(result["clips"]) == 1
    assert result["clips"][0]["score"] == 19

    final_path = Path(result["clips"][0]["file"])

    assert final_path.exists()
    assert final_path.read_bytes() == b"final video"

    assert result["clips"][0]["download_url"].startswith(
        "/download/"
    )
from openai import RateLimitError
import httpx


def test_ai_quota_error_returns_503(monkeypatch):
    import api

    fake_request = httpx.Request(
        "POST",
        "https://api.openai.com/v1/responses"
    )

    fake_response = httpx.Response(
        429,
        request=fake_request
    )

    def raise_quota_error(*args, **kwargs):
        raise RateLimitError(
            "You have no credits remaining",
            response=fake_response,
            body={"error": {"code": "insufficient_quota"}}
        )

    monkeypatch.setattr(
        api,
        "get_ai_client",
        lambda: MagicMock()
    )

    monkeypatch.setattr(
        api,
        "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api,
        "transcribe_audio",
        lambda path: {"segments": []}
    )

    monkeypatch.setattr(
        api,
        "select_video_clips",
        raise_quota_error
    )

    response = client.post(
        "/process-video",
        data={"mode": "ai"},
        files={
            "file": (
                "test.mp4",
                b"fake video",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "AI service temporarily unavailable"
    )



def test_keywords_mode_does_not_initialize_ai(monkeypatch):
    import api

    def forbidden_ai_call():
        raise AssertionError(
            "OpenAI must not be called in keywords mode"
        )

    monkeypatch.setattr(
        api,
        "get_ai_client",
        forbidden_ai_call
    )

    monkeypatch.setattr(
        api,
        "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api,
        "transcribe_audio",
        lambda path: {"segments": []}
    )

    monkeypatch.setattr(
        api,
        "select_video_clips",
        lambda *args, **kwargs: []
    )

    response = client.post(
        "/process-video",
        data={"mode": "keywords"},
        files={
            "file": (
                "test.mp4",
                b"fake video",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 200
    assert response.json()["clips"] == []


def test_ai_rate_limit_returns_429(monkeypatch):
    import api
    import httpx
    from openai import RateLimitError

    fake_request = httpx.Request(
        "POST",
        "https://api.openai.com/v1/responses"
    )

    fake_response = httpx.Response(
        429,
        request=fake_request
    )

    def raise_rate_limit(*args, **kwargs):
        raise RateLimitError(
            "Rate limit exceeded",
            response=fake_response,
            body={
                "error": {
                    "code": "rate_limit_exceeded"
                }
            }
        )

    monkeypatch.setattr(
        api, "get_ai_client",
        lambda: MagicMock()
    )

    monkeypatch.setattr(
        api, "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api, "transcribe_audio",
        lambda path: {"segments": []}
    )

    monkeypatch.setattr(
        api, "select_video_clips",
        raise_rate_limit
    )

    response = client.post(
        "/process-video",
        data={"mode": "ai"},
        files={
            "file": (
                "test.mp4",
                b"fake video",
                "video/mp4"
            )
        }
    )

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "AI rate limit exceeded"
    )

def test_ai_server_error_returns_503(monkeypatch):
    import api
    import httpx
    from openai import InternalServerError

    request = httpx.Request(
        "POST",
        "https://api.openai.com/v1/responses"
    )

    response = httpx.Response(
        500,
        request=request
    )

    def raise_server_error(*args, **kwargs):
        raise InternalServerError(
            "OpenAI internal server error",
            response=response,
            body={"error": {"message": "Internal error"}}
        )

    monkeypatch.setattr(
        api, "get_ai_client",
        lambda: MagicMock()
    )

    monkeypatch.setattr(
        api, "validate_video",
        lambda path: True
    )

    monkeypatch.setattr(
        api, "transcribe_audio",
        lambda path: {"segments": []}
    )

    monkeypatch.setattr(
        api, "select_video_clips",
        raise_server_error
    )

    result = client.post(
        "/process-video",
        data={"mode": "ai"},
        files={
            "file": (
                "test.mp4",
                b"fake video",
                "video/mp4"
            )
        }
    )

    assert result.status_code == 503
    assert result.json()["detail"] == (
        "AI provider temporarily unavailable"
    )
