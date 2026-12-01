# V2.4.2 frontend API contract

`openapi.json` is the response schema exposed by the FastAPI application at `GET /openapi.json`. It includes legacy routes as well as current studio and editor routes.

`responses.json` contains synthetic examples exercised by `tests/test_studio_contract.py`. Media processing and YouTube downloads are stubbed in those tests. The examples cover HTTP 202 job acceptance, queued and exporting progress, successful MP4 and URL jobs, job failure and lookup errors, invalid settings, and editor render success and validation errors. The test clock is fixed. Real stage timings, progress, and ETA vary. The legacy `file` field uses normalized path separators in these examples. For client media playback and downloads, use the relative `editor_url` and `download_url` fields.

Regenerate the schema from the repository root in the active Python 3.12 environment when an intentional API change is approved.

```powershell
.\.venv312\Scripts\python.exe -c "import json; from pathlib import Path; from api import app; Path('docs/api/openapi.json').write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + chr(10), encoding='utf-8', newline=chr(10))"
```

Update response examples and the matching tests together when intentionally changing the wire contract.
