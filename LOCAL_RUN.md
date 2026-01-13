# Локальный запуск ассистента + настройка Bitrix24

Ниже — пошаговая инструкция, как поднять сервис локально и подключить Bitrix24 так, чтобы события (Open Lines / CRM activity) прилетали на ваш локальный сервер через `ngrok`.

## 0) Требования

- Python 3.13+
- Docker + Docker Compose (для Postgres)
- `ngrok` (публичный HTTPS‑домен для вашего локального сервера)

## 1) Подготовка проекта

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Поднять Postgres:

```bash
docker compose up -d db
```

Миграции:

```bash
alembic upgrade head
```

## 2) `.env` (обязательно)

В корне проекта нужен файл `.env`.

Минимальный набор:

```env
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/assistant_loskutov

# Google Sheets (KB)
KB_SPREADSHEET_ID=17z5vcMQk7PbXH_5d9Iacvm6d0GXnnmN0h3eF6MwDK0I

# OpenAI (чтобы включить LLM-перефразирование)
OPENAI_API_KEY=...
OPENAI_MODEL=gpt-4o

# Bitrix входящий вебхук (нужен, чтобы сервис мог писать комментарии/обновлять лид)
BITRIX_WEBHOOK_URL=https://YOUR_DOMAIN.bitrix24.ru/rest/1/WEBHOOK_TOKEN/
```

Важно про `BITRIX_WEBHOOK_URL`:
- берётся в Bitrix24: **Разработчикам → Входящие вебхуки** (создать вебхук и скопировать URL);
- не публикуйте этот URL (внутри токен доступа);
- по правам вебхука включите как минимум: **CRM**, **Чаты и уведомления**, **Открытые линии** (чтобы работали `crm.*`, `imopenlines.*`).

## 3) Запуск сервера локально

Запускаем FastAPI:

```bash
uvicorn assistant_loskutov.main:app --reload --port 8000
```

Проверка:

```bash
curl http://127.0.0.1:8000/health
```

## 4) Проброс наружу через ngrok

В отдельном окне:

```bash
ngrok http 8000
```

Скопируйте публичный HTTPS URL вида `https://<something>.ngrok-free.app`.

Полезно: панель запросов ngrok — `http://127.0.0.1:4040/inspect/http`.

## 5) Bitrix24: привязка событий (`event.bind`) на ваш ngrok

### 5.1 Создать локальное приложение (чтобы получить `access_token` для `event.bind`)

Bitrix24: **Разработчикам → Другое → Локальное приложение**.

1) Вставьте ваш ngrok‑домен в два поля URL (как в интерфейсе Bitrix24).
2) Отметьте **«Используем только API»**.
3) В **«Настройка прав»** выберите:
   - **CRM**
   - **Чаты и уведомления**
   - **Открытые линии**
4) Нажмите **Сохранить**.

После сохранения Bitrix отправит запрос — откройте `http://127.0.0.1:4040/inspect/http`, найдите запрос от Bitrix и скопируйте `access_token`.

### 5.2 Забиндить события на ваш handler

Подставьте:
- `ACCESS_TOKEN` — токен из ngrok‑инспектора,
- `B24_DOMAIN` — домен вашего Bitrix24,
- `NGROK_URL` — ваш публичный ngrok URL.

```bash
B24_DOMAIN="b24-vq00ys.bitrix24.ru"
NGROK_URL="https://your-ngrok-domain.ngrok-free.app"
ACCESS_TOKEN="paste_here"

# Сообщения из Открытых линий
curl -sS -X POST "https://${B24_DOMAIN}/rest/event.bind.json" \
  -d "auth=${ACCESS_TOKEN}" \
  -d "event=OnOpenLineMessageAdd" \
  -d "handler=${NGROK_URL}/bitrix/events"

# Триггеры по CRM activity (если используете этот путь)
curl -sS -X POST "https://${B24_DOMAIN}/rest/event.bind.json" \
  -d "auth=${ACCESS_TOKEN}" \
  -d "event=ONCRMACTIVITYADD" \
  -d "handler=${NGROK_URL}/events/bind"

curl -sS -X POST "https://${B24_DOMAIN}/rest/event.bind.json" \
  -d "auth=${ACCESS_TOKEN}" \
  -d "event=ONCRMACTIVITYUPDATE" \
  -d "handler=${NGROK_URL}/events/bind"
```

Ожидаемый ответ Bitrix: `"result": true`.

Важно:
- `handler` должен указывать **точный путь** (`/bitrix/events` или `/events/bind`). Если указать только домен без пути, Bitrix будет POST‑ить в `/` и вы увидите `404`.

## 6) Проверка end-to-end

1) Напишите сообщение в канал, подключенный к Open Lines (WhatsApp/Avito/…).
2) Убедитесь, что запрос дошёл до вашего сервера (видно в логах uvicorn / в ngrok inspector).
3) В карточке лида в Bitrix должен появиться **скрытый комментарий** с draft‑ответом.

Если draft не публикуется:
- проверьте, что в `.env` задан `BITRIX_WEBHOOK_URL` (без него сервис не сможет писать в Bitrix);
- проверьте права входящего вебхука (CRM + Открытые линии);
- проверьте, что Open Lines привязывает чат к **лиду**, а не только к сделке (для обновления полей/стадий мы сейчас работаем с лидами).

