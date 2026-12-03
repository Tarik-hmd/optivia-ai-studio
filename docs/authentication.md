# V3.0.1 setup and security model

## Configure Supabase

1. Select a Supabase development project. Enable the Email provider, email/password signup, and **Confirm email**. Disable anonymous sign-ins. Keep the default confirmation and recovery links using `{{ .ConfirmationURL }}`. Use the same browser and browser profile that submitted the registration or recovery form when opening emails. Configure and test SMTP delivery before external use.
2. In Authentication → URL Configuration, set the Site URL to `http://localhost:5173/` for this development project and add that exact URL to Redirect URLs. Start Vite on that origin. The frontend uses PKCE and the Supabase SDK exchanges callback codes automatically.
3. In Authentication → JWT Signing Keys, activate an asymmetric **ECC P-256 (ES256)** or **RSA (RS256)** key. Confirm the project's `/auth/v1/.well-known/jwks.json` publishes that key. The API accepts Supabase access tokens with the exact configured project issuer, audience and role `authenticated`, valid expiration, and a UUID subject. Rotate any project still issuing legacy symmetric tokens and sign in again after activation.
4. Copy the project URL to root `SUPABASE_URL` and frontend `VITE_SUPABASE_URL`. Copy the publishable `sb_publishable_` key from the project's API Keys page into the frontend settings. The API validates using public signing keys and requires no Supabase service-role or secret key.

[Supabase password authentication](https://supabase.com/docs/guides/auth/passwords) · [Redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls) · [JWT signing keys](https://supabase.com/docs/guides/auth/signing-keys)

## Apply the database migration

Connect to the Supabase PostgreSQL database using the administrative connection shown under **Connect**. Use the direct connection when reachable or the session pooler on IPv4. Apply the migration once using the SQL Editor or from the repository root in an authenticated `psql` session:

```sql
\i supabase/migrations/202612010001_optivia_accounts.sql
create role optivia_runtime login inherit nosuperuser nocreatedb nocreaterole nobypassrls in role optivia_api;
\password optivia_runtime
```

If applying through the SQL Editor, execute the migration text and the `create role` statement there, then use `\password optivia_runtime` in the admin `psql` session to set the password without typing it into SQL history. Use the runtime login in `OPTIVIA_DATABASE_URL`, with TLS enabled. Use a connection string with `sslmode=require` at minimum, prefer `verify-full` with the proper CA when available, and URL-encode password characters in URI-format DSNs. Use the project-specific username form from the Connect dialog if using the session pooler (replace the database role name while retaining the project suffix). Keep the administrative and runtime connection strings separate.

| Table | Contents |
| --- | --- |
| `optivia_profiles` | Display name keyed to the Supabase user UUID |
| `optivia_jobs` | Job owner, durable completed project metadata and clip indexes, and the hide-from-history timestamp |
| `optivia_editor_exports` | Editor export ID bound to its job, clip index, and owner |

The migration enables and forces RLS. Browser database roles have no grants on these tables. The backend login inherits the `optivia_api` grants, sets the verified user UUID transaction-locally, and scopes queries by owner. Keep the runtime login server-side and out of administrative roles. Completed project records survive a restart, while active job progress still uses process memory and binary files still live under `exports/`.

[Connecting to Supabase PostgreSQL](https://supabase.com/docs/guides/database/connecting-to-postgres)

## Start locally on Windows

On a fresh setup, create the Python 3.12 environment with `py -3.12 -m venv .venv312` if needed and copy the examples. If the local files already exist, merge the settings without replacing local values.

```powershell
Copy-Item .env.example .env
Copy-Item frontend/.env.example frontend/.env.local
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Populate the two local files. Paste the generated value into the root media signing setting. Keep generated values out of chat, Git, and build logs. Use unquoted values with one setting per line in the root file, then load them and start the backend:

```powershell
Get-Content .env | Where-Object { $_ -match '^[A-Za-z_][A-Za-z0-9_]*=' } | ForEach-Object {
  $name, $value = $_ -split '=', 2
  [Environment]::SetEnvironmentVariable($name, $value, 'Process')
}
.\.venv312\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

In a second terminal:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --configLoader native --host localhost --port 5173 --strictPort
```

Open `http://localhost:5173/`. Verify registration, email confirmation, sign-in after reload, password recovery, and account settings. With two accounts, generate or locate one test job per account and confirm that project history, editor sources, originals and rendered exports are isolated. Ensure Fast and High Quality transcription, captions, and all prior manual media features still pass before shipping.

## Compatibility and operational limits

- Existing processing payloads, response field names and relative media paths stay in place. The frontend obtains a short-lived, path-specific capability for native video range requests and downloads. Tickets can be replayed by a holder until expiry. Keep query strings out of proxy and access logs and serve the frontend and API over HTTPS before public use.
- V2.4.2 browser-local project rows and local exports lack trustworthy account ownership. They stay on disk or in browser storage, but remain inaccessible through the authenticated API until a trusted operator establishes ownership. Rerun the original input to add it to an account. There is no client-side claim mechanism.
- Authenticated `POST /transcribe` returns HTTP 410. Use multipart `POST /transcribe-audio` for MP3, WAV or M4A. The frontend uses `/jobs` and `/jobs/url` for media processing.
- Request byte caps apply before multipart parsing. Limits include per-file video and audio caps, total multipart caps, and a smaller cap for JSON and URL requests. Rate limits are configurable fixed per-minute windows in the API process, keyed by peer IP and, for expensive work, authenticated UUID.
- YouTube import uses individual HTTPS YouTube IDs and direct compatible HTTPS MP4/M4A streams. Outbound requests and redirects are host restricted and must resolve to public addresses. Configure worker egress rules blocking private networks and metadata services before public deployment, as a second boundary against DNS/network-layer bypass. This build retains local media and in-process workers.
- Before a public deployment, validate live email and database setup with separate test accounts, add ingress limits and quotas, persistent/shared rate limiting, worker isolation and durable scheduling, media retention and deletion, HTTPS, and secret rotation. Render/export files currently remain on disk when history entries are hidden or accounts are removed.
