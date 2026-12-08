# JARVIS personal AI API

A Flask API for per-account notes and tasks with an OpenAI Responses function-calling assistant. No shell, code execution, filesystem, web browsing, calendar, or external integrations are provided. Notes and tasks, bounded arithmetic and a simple extractive summary (first 100 words, not an AI-generated summary) are supported tools. Chat messages persist in the database; the latest 20 messages are sent as context on subsequent turns. OpenAI receives the chat and any tool results needed to answer, including your notes/tasks; do not send sensitive data unless appropriate for your OpenAI account and policy. Read tools return up to 100 latest records. Confirmation requests expire after 10 minutes; no cancellation or background cleanup is implemented.

## Setup on Windows with VS Code

1. Install Python 3.11 or 3.12 and the VS Code Python extension. Run `python jarvis_installer.py` from a terminal, then open the generated `jarvis_personal_ai` folder in VS Code. The installer refuses to overwrite an existing directory.
2. In a VS Code PowerShell terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put the generated value into `JWT_SECRET_KEY` in `.env`; add your OpenAI API key to `OPENAI_API_KEY`. Select the `.venv` interpreter in VS Code. The app refuses to start without a JWT secret of at least 32 characters. SQLite defaults to `instance/jarvis.db`.

3. Create and apply the initial migration, then start the development server:

```powershell
flask --app app:create_app db init
flask --app app:create_app db migrate -m "initial schema"
flask --app app:create_app db upgrade
flask --app app:create_app run
python -m pytest -q
```

`db init` is needed once per project, not on every run. Commit the generated `migrations/` directory for deployment; after future model changes generate and review a migration before applying it. `db.create_all()` is only used by isolated tests. Back up your database before migrations.

## API and confirmation workflow

Routes are available under `/api/v1`; legacy unprefixed paths remain available. All routes except `/health`, `/auth/register`, and `/auth/login` (and their versioned equivalents) require `Authorization: Bearer <token>`. Tokens expire after one hour. Send JSON with `Content-Type: application/json`. Registration accepts `email`, `password` (10–128 characters); login returns `access_token`. Errors use HTTP status codes and generally `{"error": "..."}` (JWT errors use the extension's `msg`).

- `GET /health`, `GET /me`, `GET /notes`, `GET /tasks`
- `GET /api/v1/conversations` lists up to 100 conversations, and `GET /api/v1/conversations/<id>/messages` returns that account’s messages. Timestamps are UTC. History is stored without automatic deletion and may contain sensitive data.
- `POST /api/v1/chat` with `{"message":"..."}` creates a conversation; include `"conversation_id": 1` to continue one. The response includes its ID. A user message is saved before the AI request; on an upstream error it remains saved, and the error response includes the conversation ID. The Responses API may read notes/tasks or propose mutations. Its reply includes a `confirmations` array. A model proposal **never executes** automatically.
- `POST /confirmations` with `{"action":"create_task","arguments":{"title":"Buy milk"}}` directly proposes the same mutation without AI.
- `GET /confirmations/<id>` inspects a proposal. Review its action and arguments carefully. `POST /confirmations/<id>/confirm` with `{"confirm":true}` executes it once. IDs are user-scoped, expire, and are claimed atomically with the mutation; repeating the request cannot repeat it. If the response is lost, inspect status and resources before retrying.
- Supported actions: `create_note` (`title`, `body`); `delete_note` (`id`); `create_task` (`title`); `update_task` (`id`, `done` boolean); `delete_task` (`id`). All writes, whether proposed directly or by AI, require the confirmation step. Account registration is the exception.

Example using PowerShell:

```powershell
$base = 'http://127.0.0.1:5000/api/v1'
Invoke-RestMethod -Method Post "$base/auth/register" -ContentType 'application/json' -Body '{"email":"me@example.com","password":"a-long-password"}'
$login = Invoke-RestMethod -Method Post "$base/auth/login" -ContentType 'application/json' -Body '{"email":"me@example.com","password":"a-long-password"}'
$h = @{Authorization="Bearer $($login.access_token)"}
$p = Invoke-RestMethod -Method Post "$base/confirmations" -Headers $h -ContentType 'application/json' -Body '{"action":"create_task","arguments":{"title":"Buy milk"}}'
$p | ConvertTo-Json
Invoke-RestMethod -Method Post "$base/confirmations/$($p.confirmation_id)/confirm" -Headers $h -ContentType 'application/json' -Body '{"confirm":true}'
Invoke-RestMethod "$base/tasks" -Headers $h
Invoke-RestMethod -Method Post "$base/chat" -Headers $h -ContentType 'application/json' -Body '{"message":"List my tasks"}'
```

## Docker and production caveats

Build `docker build -t jarvis .`. Generate migrations locally first and include them in the build. Run migrations before serving using the same persistent database and environment as the server, for example `docker run --rm --env-file .env -v jarvis-data:/app/instance jarvis flask --app app:create_app db upgrade`, then `docker run --env-file .env -v jarvis-data:/app/instance -p 5000:5000 jarvis`. Never bake secrets into an image. Use HTTPS, secure secret management, backups and a production database for multi-worker deployments. In-memory rate limiting is per process and resets on restart; use shared Redis storage (`pip install redis` and set `RATELIMIT_STORAGE_URI`) for multiple workers. Rate limits are IP-based; configure trusted proxy handling explicitly if behind a proxy. No refresh tokens, revocation, password reset, email verification, or account deletion are implemented. JWT bearer tokens must be protected. This is a starter API, not a security certification.

## Docker Compose with PostgreSQL

Copy `.env.example` to `.env`, set `JWT_SECRET_KEY`, `OPENAI_API_KEY`, and `POSTGRES_PASSWORD`. For the Compose connection URL, use a URL-safe alphanumeric password (avoid URL-reserved characters). The database is private to the Compose network and stored in a named volume. The app uses psycopg 3 through `postgresql+psycopg`. Existing SQLite users need a migration for the new tables; `create_all` does not upgrade existing schemas.

Generate and review migrations locally first as described above, then run `docker compose build`, `docker compose run --rm app flask --app app:create_app db upgrade`, and `docker compose up -d`. Migration files are not included in the installer, so generate them before building the image. Compose does not automatically run migrations. Back up data before upgrades; `docker compose down -v` deletes the database volume. PostgreSQL, Compose, and a real OpenAI integration require independent environment-specific verification.

The source is organized into `jarvis/extensions.py`, `jarvis/models.py`, and `jarvis/api.py`; `app.py` remains the compatibility entry point. Calculator expressions support only numbers, parentheses, unary signs, and +, -, *, /, %. The summary tool truncates text and is not a semantic summarizer.
