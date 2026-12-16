# Assenzo: API

REST API for Assenzo, an assessment platform for hiring, training and teaching.
Creators draft questions with AI, participants take timed assessments, and written
answers are scored automatically with feedback.

**[Try the live demo](https://assenzo.vercel.app)**: one click, no sign-up. The free API host sleeps
when idle, so the first visit can take about a minute.

The web app lives in a separate repository,
[assenzo-web](https://github.com/Anirudh-Jain/assenzo-web).

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| W["<b>Web app</b><br/>Next.js on Vercel"]
    W -->|REST + JWT| A["<b>API</b><br/>FastAPI on Render"]
    A -->|SQL| D[("PostgreSQL + pgvector<br/>Neon")]
    A -->|prompts| Q["Any OpenAI-compatible AI<br/>Groq by default"]
    A -->|text| G["Gemini embeddings<br/>optional"]
    A -->|fetch| P["Web pages<br/>added by creators"]
    %% Invisible: keeps GitHub's zoom buttons off the last box.
    P ~~~ S["#nbsp;#nbsp;#nbsp;#nbsp;#nbsp;#nbsp;"]
    style S fill:none,stroke:none
```

**Stack:** Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL with
pgvector, Docker, uv

## How it works

- **Swappable AI provider.** One client talks to Groq, Gemini, OpenRouter or any
  other OpenAI-compatible API. Responses use strict JSON schemas, with JSON mode
  as a fallback, and are always validated before they are saved.
- **Questions from your own material (RAG).** Creators add PDF, Word, text and
  Markdown files, web pages or pasted text. Each is split into labelled passages
  with Gemini embeddings. When generating, pgvector similarity and PostgreSQL
  full-text search are merged with reciprocal rank fusion, and the AI writes only
  from the best passages. Every question keeps a copy of the passage it came from.
  If the material does not cover the topic, the creator is told so.
- **Safe link reading.** Links only connect to public addresses. The checked address
  is the one connected to, every redirect is checked again, and size and time are
  limited.
- **Background scoring.** Submitting returns at once. Multiple-choice and
  true/false answers are scored by exact match; only written answers use AI, sent
  together to save quota. Failed scoring can be retried and keeps finished points,
  and scoring cut short by a restart resumes at startup.
- **Several correct options.** Participants select all that apply. Each correct
  option earns a share of the points and each wrong one takes a share away, never
  below zero, so selecting everything does not pay off.
- **Shuffled questions.** Questions are grouped by points, lowest first, and
  shuffled within each group. The order differs between participants but stays
  fixed for each attempt, with nothing extra to store.
- **Server-enforced limits.** One timed attempt per participant, with autosave. Late
  answers are ignored, and abandoned attempts are closed with the answers saved so
  far. Row locks keep simultaneous saves and submits consistent.
- **Signs of cheating, not verdicts.** If the creator turns it on, the browser
  reports when a participant leaves the page or pastes long text, and the creator
  sees it beside the answers. It never changes a score, because a browser can be
  tampered with and a notification can look like an absence. Participants are told
  before they start. Multiple-choice options are shuffled for everyone.
- **Optional full screen.** The questions are covered while a participant is out of
  full screen. A browser can always be left, so this records exits and never ends an
  attempt. Devices without full screen, such as iPhones, are let in and marked.
- **Access control.** Creators only reach their own assessments. Participants never
  receive the answer key before their result is final.
- **Demo workspaces.** `POST /auth/demo` creates a private creator, participant and
  sample assessment, so visitors can try everything without signing up.

## Design

Every request passes through the web app, which the sequences leave out.

### Writing questions from a creator's material

```mermaid
sequenceDiagram
    actor C as Creator
    participant A as API
    participant D as PostgreSQL
    participant G as Gemini
    participant Q as AI provider

    Note over C,Q: Add a source
    C->>A: File, link or text
    A->>A: Extract text, split into passages
    A->>G: Passages
    G-->>A: One vector per passage
    A->>D: Save passages and vectors

    Note over C,Q: Generate questions
    C->>A: Topic and chosen sources
    A->>G: Topic
    G-->>A: Vector
    A->>D: Search by meaning and by keywords
    D-->>A: Two ranked lists
    A->>A: Merge them, keep the best 8
    A->>Q: Topic and passages
    Q-->>A: Questions, each naming its passage
    A->>D: Save questions with their passages
    A-->>C: Questions to review
```

With 8 passages or fewer, all are used without a search. If Gemini fails during a
search, keywords are used alone.

### Scoring an attempt

```mermaid
sequenceDiagram
    actor P as Participant
    participant A as API
    participant D as PostgreSQL
    participant Q as AI provider

    loop While answering
        P->>A: Autosave
        A->>D: Lock the attempt, save answers
    end
    P->>A: Submit
    A->>D: Set status to grading
    A-->>P: Returns at once
    Note over A,Q: In the background
    A->>A: Score choices without AI
    A->>Q: Written answers, in batches
    Q-->>A: Points and feedback
    A->>D: Save scores, set status to graded
```

If the AI fails, the attempt becomes `grading_failed` and the creator can retry it.
If the server restarts, attempts still in `grading` continue at startup.

### Database

```mermaid
erDiagram
    users ||--o{ exams : creates
    users ||--o{ submissions : starts
    users ||--o{ sources : owns
    exams ||--o{ questions : has
    exams ||--o{ submissions : has
    questions ||--o{ submission_answers : "answered in"
    submissions ||--o{ submission_answers : has
    submissions ||--o{ activity_events : records
    sources ||--o{ passages : "split into"

    users {
        uuid id PK
        string email UK
        string role "teacher or student"
        uuid workspace_id "demo only"
    }
    exams {
        uuid id PK
        uuid created_by FK
        int duration_minutes
        decimal pass_percentage
        bool is_published
        bool record_activity
        bool block_paste
        bool full_screen
    }
    questions {
        uuid id PK
        uuid exam_id FK
        string question_type
        string correct_answer
        int marks
        json citation "copy of the passage"
    }
    submissions {
        uuid id PK
        uuid student_id FK
        uuid exam_id FK
        string status
        decimal final_score
    }
    submission_answers {
        uuid id PK
        uuid submission_id FK
        uuid question_id FK
        string answer
        decimal marks_obtained
        string feedback
    }
    activity_events {
        uuid submission_id PK, FK
        uuid id PK
        string kind "away, paste or full screen"
        int amount "seconds or characters"
        uuid question_id FK
    }
    sources {
        uuid id PK
        uuid owner_id FK
        string kind "file, text or link"
        string url
    }
    passages {
        uuid id PK
        uuid source_id FK
        string location "page or heading"
        string text
        vector embedding "768 numbers"
    }
```

Only the main columns are shown. A participant can have one attempt per assessment.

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
| `EMBEDDING_API_KEY` | Optional [Gemini](https://aistudio.google.com) key that lets creators add sources |
| `EMBEDDING_MODEL` | Default `gemini-embedding-2`. After a change, add all sources again |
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
products. Review the provider's terms before scoring real people's answers or adding
confidential sources.

## Tests

```powershell
uv run pytest
```

Tests use SQLite and a fake AI provider. Set `TEST_DATABASE_URL` to run them on
PostgreSQL with [pgvector](https://github.com/pgvector/pgvector), which the search
tests need. **The tests erase that database**, so use an empty one. CI runs both.

`uv run python -m evals.search_quality` measures how often search finds the right
passage. It needs a PostgreSQL `DATABASE_URL` and, for similarity search, an
`EMBEDDING_API_KEY`.

## Deploy for free

1. **Database:** create a project on [Neon](https://neon.com) and copy its
   connection string.
2. **AI keys:** create one with a provider from the table above and, to let creators
   add sources, one for [Gemini](https://aistudio.google.com).
3. **Backend:** on [Render](https://render.com), choose New > Blueprint and select
   this repository. `render.yaml` sets everything up. If you are not asked for
   `DATABASE_URL`, `AI_API_KEY` and `EMBEDDING_API_KEY`, add them on the service's Environment page and
   keep the variables already there. To use another provider, also change `AI_BASE_URL` and
   `AI_MODEL`. Migrations run on every start.
4. **Check** that `https://<your-service>.onrender.com/health/ready` says `ready`.
5. **Frontend:** import the frontend repository on [Vercel](https://vercel.com) and
   set `BACKEND_URL` to the Render URL.

Render's free services sleep after 15 idle minutes and take about a minute to
wake. The web app shows a notice while that happens.

## Known limits

- Rate limits are kept in memory, so they assume a single instance.
- Sources are limited to 20 per creator and about 40 pages each. Scanned pages and
  websites that need a login or JavaScript cannot be read.
- Anyone can register as a creator; there is no approval or email verification.
