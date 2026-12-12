# Assenzo: API

REST API for Assenzo, an assessment platform for hiring, training and teaching.
Creators draft questions with AI, participants take timed assessments, and written
answers are scored automatically with feedback.

**[Try the live demo](https://ai-powered-assessment.vercel.app)**: one click, no sign-up. The free API host sleeps
when idle, so the first visit can take about a minute.

The web app lives in a separate repository,
[ai-powered-assessment-frontend](https://github.com/Anirudh-Jain/ai-powered-assessment-frontend).

```
Browser ──> Next.js (Vercel) ──> FastAPI (Render) ──> PostgreSQL (Neon)
            httpOnly cookie      JWT bearer      └──> any OpenAI-compatible AI API
```

**Stack:** Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, Docker, uv

## How it works

- **Swappable AI provider.** One client talks to Groq, Gemini, OpenRouter or any
  other OpenAI-compatible API. Responses use strict JSON schemas, with JSON mode
  as a fallback, and are always validated before they are saved.
- **Background scoring.** Submitting returns at once. Multiple-choice and
  true/false answers are scored by exact match; only written answers use AI, sent
  together to save quota. Failed scoring can be retried and keeps finished points,
  and scoring cut short by a restart resumes at startup.
- **Shuffled questions.** Questions are grouped by points, lowest first, and
  shuffled within each group. The order differs between participants but stays
  fixed for each attempt, with nothing extra to store.
- **Server-enforced limits.** One timed attempt per participant, with autosave. Late
  answers are ignored, and abandoned attempts are closed with the answers saved so
  far. Row locks keep simultaneous saves and submits consistent.
- **Access control.** Creators only reach their own assessments. Participants never
  receive the answer key before their result is final.
- **Demo workspaces.** `POST /auth/demo` creates a private creator, participant and
  sample assessment, so visitors can try everything without signing up.

The code, database and API keep their original names: `exam` is an assessment,
`teacher` a creator, `student` a participant, `submission` an attempt and `marks`
are points.

## Run the full stack with Docker

Clone both repositories side by side, then:

```powershell
Copy-Item .env.example .env
```

Set `JWT_SECRET` (at least 32 characters) and `AI_API_KEY` in `.env`, then:

```powershell
docker compose up --build
```

Open http://localhost:3000 for the app or http://localhost:8000/docs for the API.

## Run the backend alone

This needs [uv](https://docs.astral.sh/uv/) and PostgreSQL's `libpq` on `PATH`.
Point `DATABASE_URL` in `.env` at your database, using `localhost` instead of
`postgres` as the host. The Compose database is published on port 5433.

```powershell
uv sync --group dev
uv run alembic upgrade head
uv run fastapi dev
```

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET` | Signs access tokens; at least 32 characters |
| `AI_API_KEY` | Key for the AI provider. Without it, everything except AI works |
| `AI_BASE_URL`, `AI_MODEL` | Provider and model, see below |
| `AI_TIMEOUT_MS` | Limit for each AI request (default 60000) |
| `AI_REASONING_EFFORT` | Default `low`; leave empty if the model rejects it |
| `JWT_EXPIRATION_HOURS` | Default 24 |
| `LOG_LEVEL` | Default `INFO` |

| Provider | `AI_BASE_URL` | Example `AI_MODEL` |
|---|---|---|
| [Groq](https://console.groq.com) (default) | `https://api.groq.com/openai/v1` | `openai/gpt-oss-20b` |
| [Gemini](https://aistudio.google.com) | `https://generativelanguage.googleapis.com/v1beta/openai/` | `gemini-3.8-flash` |
| [OpenRouter](https://openrouter.ai) | `https://openrouter.ai/api/v1` | a model with structured outputs |

Free AI plans have request limits and may use submitted content to improve their
products. Review the provider's terms before scoring real people's answers.

## Tests

```powershell
uv run pytest
```

Tests use SQLite and a fake AI provider. Set `TEST_DATABASE_URL` to run them on
PostgreSQL. **The tests erase that database**, so use an empty one. CI runs both.

## Deploy for free

1. **Database:** create a project on [Neon](https://neon.com) and copy its
   connection string.
2. **AI key:** create one with a provider from the table above.
3. **Backend:** on [Render](https://render.com), choose New > Blueprint and select
   this repository. `render.yaml` sets everything up. If you are not asked for
   `DATABASE_URL` and `AI_API_KEY`, add them on the service's Environment page and
   keep the variables already there. To use another provider, also change `AI_BASE_URL` and
   `AI_MODEL`. Migrations run on every start.
4. **Check** that `https://<your-service>.onrender.com/health/ready` says `ready`.
5. **Frontend:** import the frontend repository on [Vercel](https://vercel.com) and
   set `BACKEND_URL` to the Render URL.

Render's free services sleep after 15 idle minutes and take about a minute to
wake. The web app shows a notice while that happens.

## Known limits

- Rate limits are kept in memory, so they assume a single instance.
- Anyone can register as a creator; there is no approval or email verification.
