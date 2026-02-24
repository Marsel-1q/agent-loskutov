# assistent_loskutov

MVP “суфлёр” ассистента для репетитора (Bitrix24 Open Lines → backend → draft‑ответ в таймлайне лида).

стек: Python 3.13+, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL (Docker Compose), httpx (Bitrix24/OpenAI/Google Sheets)

См. подробное ТЗ/архитектуру: `plan.md`.
Разбивка по этапам: `mvp_stages.md`.

---

## Локальный запуск (Этап 1)

### 1) Зависимости
- Python 3.13+
- Docker (для Postgres)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### 2) Postgres

```bash
docker compose up -d db
```

### 3) Конфиг

```bash
cp .env.example .env
```

Минимум нужно задать `DATABASE_URL`. Остальные переменные можно оставить пустыми на Этапе 1.

### 4) Миграции

```bash
alembic upgrade head
```

### 5) Запуск API

```bash
uvicorn assistant_loskutov.main:app --reload --port 8000


```

### 5.1) Запуск worker (для debounce-режима)

Если включен `REPLY_DEBOUNCE_ENABLED=true`, обязательно запусти отдельный worker-процесс:

```bash
python -m assistant_loskutov.workers.reply_job_worker
```

Проверка:

```bash
curl http://127.0.0.1:8000/health
```

### 6) Тестовый входящий “event”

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

Ответ будет содержать `draft_text` и `state` (на Этапе 2), а в БД появятся 2 сообщения: `in` и `out_draft`.

Если включен debounce (`REPLY_DEBOUNCE_ENABLED=true`), webhook обычно возвращает:
- `queued=true`
- `reply_job_id`
- `reply_due_at`

А `draft_text` появляется позже, когда worker обработает job и опубликует draft в Bitrix.

### 7) Тесты

```bash
pytest
```

---

## Этап 2 (KB + FSM + LLM)

### Google Sheets (KB)
Если таблица публичная “Anyone with link can view”, достаточно указать её ID или URL:

```env
KB_SPREADSHEET_ID=https://docs.google.com/spreadsheets/d/<ID>/edit?usp=sharing
```

Ожидаемые названия листов:
- `Цены`
- `Расписание`
- `Шаблоны сообщений`
- `faq`
- `Ссылки на ВК`

Формат листа `Расписание`:
- **Обычный**: колонки `предмет`, `день недели`, `время`, `формат` (можно без части колонок).
- **Слоты пробного урока** (упрощённый): колонки `предмет`, `расписание уроков` — во 2-й колонке перечислите доступные времена (например: `10:30, 11:10, 13:30, 17:00`).

На этапе `INVITE_TRIAL` ассистент подставляет слоты пробного урока из этого листа в draft‑ответ.

### OpenAI
Ключ **не добавляй в репозиторий**, только в локальный `.env`:

```env
OPENAI_API_KEY=...
OPENAI_MODEL=gpt-4o
```

## Переменные окружения

См. `.env.example`.

- `DATABASE_URL` — например: `postgresql+psycopg://postgres:postgres@localhost:5432/assistant_loskutov`
- `BITRIX_WEBHOOK_URL` — базовый URL входящего вебхука Bitrix24 (для следующих этапов), пример: `https://YOUR_DOMAIN.bitrix24.ru/rest/1/WEBHOOK_TOKEN/`
- `BITRIX_TIMEOUT_SECONDS` — таймаут вызовов Bitrix API (сек).
- `BITRIX_DRAFT_COMMENT_HIDDEN` — публиковать draft‑комментарий как скрытый (`true/false`, по умолчанию `true`).
- `BITRIX_LEAD_FIELD_STATE` — UF‑поле лида для `state` (например, `UF_CRM_...`).
- `BITRIX_LEAD_FIELD_EXAM_TYPE` — UF‑поле лида для `exam_type`.
- `BITRIX_LEAD_FIELD_SUBJECT` — UF‑поле лида для `subject`.
- `BITRIX_LEAD_FIELD_ROLE` — UF‑поле лида для `role`.
- `BITRIX_LEAD_FIELD_NEED_HUMAN` — UF‑поле лида для `need_human` (записывается `Y/N`).
- `BITRIX_LEAD_FIELD_PRIORITY` — UF‑поле лида для `priority` (`P1..P5`).
- `ALERTS_WEBHOOK_URL` — опциональный URL для POST-алертов при `reply_job FAILED` (если пусто, алерт только в логах).
- `REPLY_DEBOUNCE_ENABLED` — включает новый async debounce-режим (`true/false`).
- `REPLY_DEBOUNCE_SECONDS` — базовое окно тишины перед ответом (по умолчанию `120`).
- `REPLY_EARLY_FLUSH_SECONDS` — ранний flush (по умолчанию `120`), когда уже собраны ключевые факты (`exam_type` + `subject`).
- `REPLY_MAX_WAIT_SECONDS` — максимальная длина окна агрегации (по умолчанию `120`).
- `REPLY_WORKER_POLL_SECONDS` — интервал опроса очереди worker-ом.
- `REPLY_WORKER_MAX_ATTEMPTS` — максимум попыток обработки job.
- `REPLY_WORKER_LOCK_TIMEOUT_SECONDS` — TTL lock для `PROCESSING` job (после истечения job переедет в `RETRY`).
- `REPLY_RETRY_SCHEDULE_SECONDS` — фиксированный backoff retry, строка секунд через запятую (например, `10,30,120,300,600`).
- `KB_SPREADSHEET_ID` — ID или URL Google Sheets (публичной) с базой знаний.
- `KB_TTL_SECONDS` — TTL кэша KB (сек).
- `OPENAI_API_KEY` — ключ OpenAI.
- `OPENAI_MODEL` — модель (например, `gpt-4o`).
- `OPENAI_BASE_URL` — базовый URL OpenAI API (по умолчанию `https://api.openai.com/v1`).
- `OPENAI_TIMEOUT_SECONDS` — таймаут LLM (сек).
- `LLM_REWRITE_FUNNEL_ENABLED` — разрешает LLM переформулировать ответы в funnel-state (`ASK_EXAM_TYPE/INVITE_TRIAL/ASK_ROLE/SEND_VK_LINK`) с последующей state-aware валидацией и fallback на deterministic draft.
- `LLM_FACTS_ASSIST_ENABLED` — включает LLM-помощник извлечения фактов (`true/false`).
- `LLM_FACTS_ASSIST_MODE` — режим помощника фактов: `shadow` (только лог) или `enforce` (валидированные факты применяются).

## Режимы работы `/bitrix/events`

- `REPLY_DEBOUNCE_ENABLED=false`:
  - старый sync-режим;
  - draft генерируется прямо в webhook;
  - в ответе обычно есть `draft_text`.

- `REPLY_DEBOUNCE_ENABLED=true`:
  - ingest-only webhook (быстрый ACK + постановка задачи в очередь);
  - worker агрегирует серию коротких сообщений и отправляет один связный ответ;
  - если worker не запущен, ответы будут копиться в `reply_jobs` и не публиковаться.


НЕ ТРОГАТЬ!!!!

Тип: Локальное приложение (или “свой сценарий”)
Redirect URI (URL для перенаправления) поставь, например:
https://parodistically-indicatory-lesa.ngrok-free.dev/bitrix/oauth/callback
Сохрани — Bitrix покажет:

client_id
client_secret
(их никому не показывай)

Шаг 3. Получи code (в браузере)
Открой ссылку (подставь CLIENT_ID и тот же redirect_uri один-в-один):

https://b24-vq00ys.bitrix24.ru/oauth/authorize/?client_id=CLIENT_ID&response_type=code&redirect_uri=https%3A%2F%2Fparodistically-indicatory-lesa.ngrok-free.dev%2Fbitrix%2Foauth%2Fcallback
После подтверждения Bitrix перенаправит тебя на redirect_uri?...code=XXXX.

Важно: даже если у тебя там будет 404 — это нормально. Главное: скопируй code из адресной строки.

Шаг 4. Обменивай code на access_token
В терминале (подставь свои значения; не присылай их мне):

curl -sS "https://oauth.bitrix.info/oauth/token/?grant_type=authorization_code&client_id=CLIENT_ID&client_secret=CLIENT_SECRET&code=CODE&redirect_uri=https://parodistically-indicatory-lesa.ngrok-free.dev/bitrix/oauth/callback"

В ответе будет JSON с:

access_token
refresh_token
expires_in
Шаг 5. Забинди события на твой handler (вот тут используется access_token)
Обрати внимание на URL: без /rest/1/<token>/ — тут обычный /rest/... + auth=....

```bash
curl -sS -X POST "https://b24-vq00ys.bitrix24.ru/rest/event.bind.json" \
  -d "auth=ACCESS_TOKEN" \
  -d "event=ONCRMACTIVITYADD" \
  -d "handler=https://parodistically-indicatory-lesa.ngrok-free.dev/bitrix/events"

curl -sS -X POST "https://b24-vq00ys.bitrix24.ru/rest/event.bind.json" \
  -d "auth=ACCESS_TOKEN" \
  -d "event=ONCRMACTIVITYUPDATE" \
  -d "handler=https://parodistically-indicatory-lesa.ngrok-free.dev/bitrix/events"
Ожидаешь: "result":true.

curl -sS -X POST "https://b24-vq00ys.bitrix24.ru/rest/event.bind.json" \
  -d "auth=52cd4a69007f5046007efd5c0000000100000779160b2bed753dadec658c9126a5464e" \
  -d "event=OnOpenLineMessageAdd" \
  -d "handler=https://unslotted-noncombustive-romelia.ngrok-free.dev/bitrix/events"
  
```
