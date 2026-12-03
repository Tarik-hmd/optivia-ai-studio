# V3.0.1 frontend API contract

`openapi.json` is the schema exposed at `GET /openapi.json`. V3.0.1 preserves the V2.4.2 processing and editor payloads and adds JWT authentication and resource ownership. The V2.4.2 snapshot is available from the release commit.

- Send `Authorization: Bearer <Supabase access token>` to account, project, job, editor and legacy processing routes. Health and schema remain public. Invalid, missing and expired credentials return HTTP 401. Resource operations return 404 for another account?s job or export.
- `GET /account/plan` returns the authenticated account's `free` or `pro` plan. A trusted Supabase administrator can set `optivia_plan: "pro"` in Auth app metadata. Sign in again to pick up a changed claim. Optivia reads this verified claim for plan display.
- `POST /jobs/{job_id}/cancel` is owner-only. Queued work transitions directly to `cancelled`. Running work returns `cancelling` and stops at the next processing checkpoint. Continue polling the job until `cancelled`. Completed, failed or finalizing jobs return HTTP 409.
- `GET /account/profile` returns `{ "display_name": "" }` for a new profile. `PATCH /account/profile` accepts only `display_name` (maximum 80 characters).
- `GET /projects` returns completed projects as `{ name, result }[]`. `DELETE /projects/{job_id}` returns 204 and hides an owned completed project from history. It preserves any existing local exports.
- `POST /media/ticket` takes `{ "path": "<relative API media path>" }` and returns `{ url, expires_in }` after verifying ownership. Use that URL for native video seek and download. Media GETs also accept bearer authentication directly. Treat ticket query strings as bearer secrets.
- Oversized requests or uploads return HTTP 413, and rate limits return HTTP 429 with `Retry-After`. Authenticated legacy server-path transcription returns HTTP 410. Use the audio upload route instead.

Setup and migration details are in [V3.0.1 setup and security model](../authentication.md).

`responses.json` contains synthetic examples exercised by `tests/test_studio_contract.py`. Media processing and YouTube downloads are stubbed in those tests. The examples cover HTTP 202 job acceptance, queued and exporting progress, successful MP4 and URL jobs, job failure and lookup errors, invalid settings, and editor render success and validation errors. The test clock is fixed. Real stage timings, progress, and ETA vary. The legacy `file` field uses normalized path separators in these examples. For client media playback and downloads, use the relative `editor_url` and `download_url` fields.

Regenerate the schema from the repository root in the active Python 3.12 environment when an intentional API change is approved.

```powershell
.\.venv312\Scripts\python.exe -c "import json; from pathlib import Path; from api import app; Path('docs/api/openapi.json').write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + chr(10), encoding='utf-8', newline=chr(10))"
```

Update response examples and the matching tests together when intentionally changing the wire contract.
