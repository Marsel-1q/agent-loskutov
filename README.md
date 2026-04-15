# AI Agent Loskutov

[![CI](https://github.com/Marsel-1q/agent-loskutov/actions/workflows/ci.yml/badge.svg)](https://github.com/Marsel-1q/agent-loskutov/actions/workflows/ci.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?logo=fastapi)](https://fastapi.tiangolo.com/)
[![License: Proprietary](https://img.shields.io/badge/License-Proprietary-red.svg)](#license)

An AI-powered sales assistant for a tutoring business. Integrates with Bitrix24 CRM to handle incoming messages from WhatsApp, Telegram, and other channels — conducts a sales funnel conversation, extracts client facts, and books trial lessons automatically.

## Features

- **Multi-channel messaging** — receives messages via Bitrix24 Open Lines (WhatsApp, Telegram, VK)
- **Sales funnel FSM** — guides conversation through states: greeting → exam type → subject → role detection → trial lesson offer → handoff
- **Knowledge base from Google Sheets** — prices, schedule, FAQ, message templates, social links
- **LLM-powered responses** — OpenAI GPT-4o with deterministic fallback templates
- **Message aggregation (debounce)** — batches rapid client messages into a single coherent reply
- **CRM automation** — fills custom lead fields (state, exam type, subject, role, priority), advances lead stage
- **Manager handoff** — seamlessly transfers to a human manager when needed, leaving timeline comments
- **Lead ownership protection** — never touches leads already claimed by a manager
- **Dual mode** — test mode (timeline comments only) and production mode (direct client messages)

## Architecture

```
assistant_loskutov/
├── api/              # FastAPI routes, schemas, webhook handler
├── bitrix/           # Bitrix24 REST API client (CRM, Open Lines, IM)
├── core/             # Settings (pydantic-settings), dependency injection
├── db/               # SQLAlchemy models, sessions, Alembic migrations
├── dialog/           # FSM orchestrator, handoff detector, prioritization
├── kb/               # Google Sheets knowledge base (prices, schedule, FAQ)
├── llm/              # OpenAI service, prompt templates
├── services/         # Business logic: publish, history sync, reply generation
└── workers/          # Background worker (debounce reply jobs)
```

### Data Flow

```
Bitrix24 Open Lines
  → Webhook POST /bitrix/events
  → Event parsing + chat history sync
  → FSM orchestrator (state determination, draft reply)
  → LLM rewrite (optional)
  → Publish to Bitrix (comment / direct message)
  → Update CRM lead fields
```

When `REPLY_DEBOUNCE_ENABLED=true`, the webhook only saves the message and queues a job. A background worker aggregates the message series and replies with a single response.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| **Framework** | FastAPI, Uvicorn |
| **Database** | PostgreSQL, SQLAlchemy 2, Alembic |
| **HTTP** | httpx |
| **LLM** | OpenAI GPT-4o |
| **Knowledge Base** | Google Sheets API |
| **Config** | pydantic-settings |
| **Observability** | Langfuse (optional) |
| **Deployment** | Docker, docker-compose |
| **CI/CD** | GitHub Actions |

## Quick Start

### 1. Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### 2. Start PostgreSQL

```bash
docker compose up -d db
```

### 3. Configure

```bash
cp .env.example .env
# Fill in DATABASE_URL, BITRIX_WEBHOOK_URL, OPENAI_API_KEY, KB_SPREADSHEET_ID
```

### 4. Run migrations

```bash
alembic upgrade head
```

### 5. Start the API server

```bash
uvicorn assistant_loskutov.main:app --reload --port 8000
```

### 6. Start the background worker (required when `REPLY_DEBOUNCE_ENABLED=true`)

```bash
python -m assistant_loskutov.workers.reply_job_worker
```

### 7. Verify

```bash
curl http://127.0.0.1:8000/health
```

## Docker (Production)

Two services deployed via `docker/docker-compose.yml`:

| Service | Description |
|---------|-------------|
| `ai-agent-loskutov` | API server (port 8005) |
| `ai-agent-loskutov-worker` | Background debounce worker |

```bash
cd docker
docker compose up -d
```

## Tests

```bash
pytest
```

Tests use SQLite in-memory — no Docker or Postgres required.

## Test Request

```bash
curl -X POST http://127.0.0.1:8000/bitrix/events \
  -H 'Content-Type: application/json' \
  -d '{
    "openline_chat_id": "chat-1",
    "external_message_id": "msg-1",
    "text": "Hello! How much does a session cost?",
    "source": "whatsapp",
    "lead_id": "123"
  }'
```

## Environment Variables

See `.env.example` for the full list. Key variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection string | — |
| `AGENT_PROD_MODE` | `true` = direct messages, `false` = comments only | `false` |
| `BITRIX_WEBHOOK_URL` | Bitrix24 incoming webhook URL | — |
| `OPENAI_API_KEY` | OpenAI API key | — |
| `KB_SPREADSHEET_ID` | Google Sheets ID or URL | — |
| `REPLY_DEBOUNCE_ENABLED` | Enable async debounce mode | `false` |
| `LANGFUSE_ENABLED` | Enable Langfuse observability | `false` |

## License

Proprietary. All rights reserved.
