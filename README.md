# AI Agent Loskutov

AI-ассистент для репетитора, интегрированный с Bitrix24 Open Lines. Автоматически обрабатывает входящие сообщения от клиентов (WhatsApp, Telegram и др.), ведёт диалог по воронке продаж и помогает записать на пробный урок.

## Что делает

- **Принимает сообщения** из Bitrix24 Open Lines (WhatsApp, Telegram, VK и пр.)
- **Ведёт воронку продаж**: выясняет экзамен, предмет, роль (ученик/родитель), предлагает пробный урок
- **Использует базу знаний** из Google Sheets (цены, расписание, FAQ, шаблоны)
- **Генерирует ответы** через LLM (OpenAI GPT-4o / Claude) с валидацией и fallback на детерминистические шаблоны
- **Агрегирует серии сообщений** (debounce) — клиент пишет 5 коротких сообщений, агент отвечает одним связным ответом
- **Обновляет CRM**: заполняет UF-поля лида (состояние, экзамен, предмет, приоритет), двигает стадию лида
- **Передаёт менеджеру** (handoff) при необходимости — оставляет комментарий в таймлайне без прямого сообщения клиенту
- **Не берёт чужих лидов**: если лид уже взят менеджером — агент его не трогает

## Режимы работы

| Режим | `AGENT_PROD_MODE` | Поведение |
|-------|:-:|-----------|
| **Тест** | `false` | Только timeline-комментарии (менеджер видит, клиент — нет) |
| **Прод** | `true` | Прямые сообщения клиенту + timeline-комментарий для менеджера |

В прод-режиме при handoff агент оставляет только комментарий (не пишет клиенту).

## Архитектура

```
assistant_loskutov/
├── api/              # FastAPI routes, schemas, webhook-обработчик
├── bitrix/           # Bitrix24 REST API клиент (CRM, Open Lines, IM)
├── core/             # Настройки (pydantic-settings), DI
├── db/               # SQLAlchemy модели, сессия, Alembic миграции
├── dialog/           # FSM-оркестратор, handoff-детектор, приоритизация
├── kb/               # Google Sheets KB (цены, расписание, FAQ)
├── llm/              # OpenAI/Claude сервис, prompt-шаблоны
├── services/         # Бизнес-логика: publish, history sync, reply generation
└── workers/          # Background worker (debounce reply jobs)
```

### Поток данных

```
Bitrix24 Open Lines → webhook POST /bitrix/events
  → парсинг события, синхронизация истории чата
  → FSM-оркестратор (определение состояния, draft-ответ)
  → LLM rewrite (опционально)
  → publish в Bitrix (комментарий / сообщение)
  → обновление CRM-полей лида
```

При `REPLY_DEBOUNCE_ENABLED=true` webhook только сохраняет сообщение и ставит задачу в очередь. Background worker агрегирует серию сообщений и отвечает одним ответом.

## Стек

- **Python 3.13+**, FastAPI, Uvicorn
- **SQLAlchemy 2** + Alembic (PostgreSQL)
- **httpx** — HTTP-клиент для Bitrix24, OpenAI, Google Sheets
- **pydantic-settings** — конфигурация через `.env`
- **Langfuse** — observability (опционально)
- **Docker** — деплой (docker-compose)

## Быстрый старт

### 1. Зависимости

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### 2. PostgreSQL

```bash
docker compose up -d db
```

### 3. Конфигурация

```bash
cp .env.example .env
# Заполни DATABASE_URL, BITRIX_WEBHOOK_URL, OPENAI_API_KEY, KB_SPREADSHEET_ID
```

### 4. Миграции

```bash
alembic upgrade head
```

### 5. Запуск API

```bash
uvicorn assistant_loskutov.main:app --reload --port 8000
```

### 6. Запуск worker (обязательно при `REPLY_DEBOUNCE_ENABLED=true`)

```bash
python -m assistant_loskutov.workers.reply_job_worker
```

### 7. Проверка

```bash
curl http://127.0.0.1:8000/health
```

## Docker (прод)

Проект деплоится через `docker/docker-compose.yml` — два контейнера:
- `ai-agent-loskutov` — API (порт 8005)
- `ai-agent-loskutov-worker` — background worker

```bash
cd docker
docker compose up -d
```

## Тесты

```bash
pytest
```

Тесты используют SQLite in-memory (без Docker/Postgres).

## Тестовый запрос

```bash
curl -X POST http://127.0.0.1:8000/bitrix/events \
  -H 'Content-Type: application/json' \
  -d '{
    "openline_chat_id": "chat-1",
    "external_message_id": "msg-1",
    "text": "Здравствуйте! Сколько стоит занятие?",
    "source": "whatsapp",
    "lead_id": "123"
  }'
```

## Переменные окружения

Полный список — см. `.env.example`. Основные:

### Общие
| Переменная | Описание | Default |
|------------|----------|---------|
| `DATABASE_URL` | PostgreSQL connection string | — |
| `AGENT_PROD_MODE` | `true` = прямые сообщения клиенту, `false` = только комментарии | `false` |

### Bitrix24
| Переменная | Описание | Default |
|------------|----------|---------|
| `BITRIX_WEBHOOK_URL` | URL входящего вебхука Bitrix24 | — |
| `BITRIX_BOT_USER_ID` | ID webhook-пользователя (для проверки владельца лида) | `1` |
| `BITRIX_TIMEOUT_SECONDS` | Таймаут Bitrix API (сек) | `30` |
| `BITRIX_DRAFT_COMMENT_HIDDEN` | Скрытый комментарий | `true` |
| `BITRIX_LEAD_STAGE_UPDATES_ENABLED` | Двигать стадию лида | `true` |
| `BITRIX_LEAD_FIELD_*` | UF-поля лида (STATE, EXAM_TYPE, SUBJECT, ROLE, NEED_HUMAN, PRIORITY) | — |
| `ALERTS_WEBHOOK_URL` | URL для POST-алертов при ошибках worker | — |

### Debounce / Worker
| Переменная | Описание | Default |
|------------|----------|---------|
| `REPLY_DEBOUNCE_ENABLED` | Async debounce-режим | `false` |
| `REPLY_DEBOUNCE_SECONDS` | Окно тишины до ответа (сек) | `120` |
| `REPLY_EARLY_FLUSH_SECONDS` | Ранний flush при наличии фактов | `120` |
| `REPLY_MAX_WAIT_SECONDS` | Макс. окно агрегации | `120` |
| `REPLY_WORKER_POLL_SECONDS` | Интервал опроса очереди | `1.0` |
| `REPLY_WORKER_MAX_ATTEMPTS` | Макс. попыток обработки | `5` |
| `REPLY_RETRY_SCHEDULE_SECONDS` | Backoff (через запятую) | `10,30,120,300,600` |

### LLM
| Переменная | Описание | Default |
|------------|----------|---------|
| `OPENAI_API_KEY` | Ключ OpenAI | — |
| `OPENAI_MODEL` | Модель | `chatgpt-4o-latest` |
| `OPENAI_BASE_URL` | Base URL API | `https://api.openai.com/v1` |
| `LLM_REWRITE_FUNNEL_ENABLED` | LLM переформулировка в funnel-стейтах | `false` |
| `LLM_FACTS_ASSIST_ENABLED` | LLM-помощник извлечения фактов | `false` |
| `LLM_FACTS_ASSIST_MODE` | `shadow` (только лог) / `enforce` (применяет) | `shadow` |

### База знаний
| Переменная | Описание | Default |
|------------|----------|---------|
| `KB_SPREADSHEET_ID` | ID или URL Google Sheets (публичная таблица) | — |

Ожидаемые листы: `Цены`, `Расписание`, `Шаблоны сообщений`, `faq`, `Ссылки на ВК`.

### Observability
| Переменная | Описание | Default |
|------------|----------|---------|
| `LANGFUSE_ENABLED` | Включить Langfuse | `false` |
| `LANGFUSE_SECRET_KEY` | Secret key | — |
| `LANGFUSE_PUBLIC_KEY` | Public key | — |
| `LANGFUSE_BASE_URL` | URL Langfuse | `https://cloud.langfuse.com` |

## Лицензия

Проприетарный. Все права защищены.
