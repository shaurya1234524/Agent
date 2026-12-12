# AgentOS

A modular, authenticated AI agent dashboard built with Django, Django REST Framework, SQLite, vanilla JavaScript, and an OpenRouter-compatible LLM provider. The agent plans through structured JSON, chooses from a permission-checked tool registry, stores task traces and memory, and reports a failure lever instead of silently claiming success.

## Requirements

- Python 3.10+
- pip
- An OpenRouter API key for live LLM use (optional; local mock mode works without one)

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
py manage.py migrate
py manage.py createsuperuser
py manage.py runserver
```

Open <http://127.0.0.1:8000/> and sign in with the superuser created above. The dashboard and API require authentication. The Django admin is available at `/admin/`.

The default `.env.example` uses `AGENT_PROVIDER=mock`; no key is needed. This provider supports the calculator, memory lookup, approved workspace file reading, and local task creation with deterministic behavior, and gives a clear response when no tool matches. For live planning and responses, set:

```dotenv
AGENT_PROVIDER=openrouter
OPENROUTER_API_KEY=your-server-side-key
OPENROUTER_MODEL=openai/gpt-4o-mini
```

Restart Django after environment changes. Secrets are read only by the backend and are never returned by configuration endpoints.

## Optional configuration

| Variable | Default | Description |
|---|---|---|
| `DJANGO_SECRET_KEY` | Development-only fallback | Set a strong random value for deployments. Required when `DJANGO_DEBUG=false`. |
| `DJANGO_DEBUG` | `true` | Disable for production. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated hostnames. |
| `AGENT_PROVIDER` | `mock` | `mock` or `openrouter`. |
| `OPENROUTER_MODEL` | `openai/gpt-4o-mini` | Default model used for new user configurations. |
| `AGENT_MAX_ITERATIONS` | `8` | Environment fallback; user setting is clamped to 20. |
| `AGENT_MAX_RETRIES` | `1` | Environment fallback; user setting is clamped to 3. |
| `AGENT_TASK_TIMEOUT_SECONDS` | `90` | Overall task time budget. Provider/tool calls have their own bounded timeouts. |
| `AGENT_WORKSPACE_DIR` | `workspace_files` | Approved root directory for file reading. |
| `WEB_SEARCH_PROVIDER` | `duckduckgo` | `duckduckgo` (instant-answer endpoint) or `tavily`. |
| `WEB_SEARCH_API_KEY` | empty | Server-side Tavily key when using the Tavily provider. |
| `DB_ENGINE` / `DB_NAME` | SQLite | Django database engine and database name. PostgreSQL may be selected with `django.db.backends.postgresql`. |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | empty | PostgreSQL connection settings. Install a PostgreSQL driver such as `psycopg[binary]` when using PostgreSQL. |

Place readable `.txt`, `.md`, `.csv`, `.json`, or `.log` files under the approved workspace directory. The file reader resolves paths and symlinks before access, denies traversal outside that directory, and limits reads to 1 MB.

## Project structure

```text
agent_platform/       Django settings, root URLs, WSGI
agent/                Models, APIs, agent engine, memory, tools, diagnostics
agent/migrations/     Schema migrations
templates/            Authenticated dashboard pages
static/agent/         Responsive CSS and browser-side API client
workspace_files/      Approved local file-read root (configurable)
```

## Agent behavior and safety

- The LLM returns a JSON decision containing a concise observable summary, plan, optional registered tool, validated argument object, and final response. Private chain-of-thought is not requested or stored.
- The engine records retrieved context, plan, decisions, tool inputs/outputs, retries, errors, final response, and duration. Execution records and memory are scoped to the signed-in user.
- No shell, arbitrary code execution, or unrestricted filesystem tool is registered. File access is read-only and confined to the configured workspace. Tool calls are revalidated server-side against the tool registry and the user's allowlist.
- Memory includes explicit facts/preferences, task episodes, and relevant earlier conversation messages. Users can inspect and delete individual memory records.
- Failed tasks get a recommendation under instructions, tools/workspace, or memory/context. Recommendations are advisory; the agent does not alter its own instructions or permissions.
- Browser mutations use Django CSRF protection and authenticated session APIs. DRF applies a per-user request throttle.
- Agent tasks execute synchronously in the web request, with a bounded iteration count, provider/tool timeouts, an overall budget, retries, and duplicate-call detection. A cancellation request is observed between reasoning steps; it cannot interrupt a provider request already in progress.
- Web search sends the query to the configured external provider. Choose the mock provider or disable the web-search tool if outbound search is not appropriate for your environment.
- Destructive or consequential actions are not exposed as agent tools. Deleting a memory from the UI requires explicit confirmation.

## Evaluation and checks

Run the evaluation suite in the Evaluations page or call `POST /api/evaluations/run/`. It exercises a direct question, arithmetic, memory lookup, web lookup, a multi-tool task, missing context, and tool-failure handling. Results include completion status, expected-tool selection, steps, tool success, elapsed time, failure rate, and a known synthetic memory-fixture recall check. The memory score is a small retrieval check, not a broad semantic relevance benchmark.

Run checks and tests:

```powershell
py manage.py check
py manage.py test agent
```

## API overview

- `POST /api/chat/` — run a goal; optionally supply `conversation_id`.
- `GET /api/tasks/`, `GET /api/tasks/<id>/` — list and inspect traces.
- `POST /api/tasks/<id>/cancel/` — request cancellation at the next safe checkpoint.
- `GET /api/conversations/`, `GET /api/conversations/<id>/` — user-owned history.
- `GET /api/memories/?q=...`, `DELETE /api/memories/<id>/` — manage memory.
- `GET /api/tools/`, `GET|PATCH /api/configuration/` — inspect tools and update user-level settings.
- `GET /api/dashboard/`, `GET /api/diagnostics/`, `GET /api/evaluations/`, `POST /api/evaluations/run/`.

