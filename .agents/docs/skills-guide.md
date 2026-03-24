# Skills в Claude Code - Полное руководство

## Содержание

- [Что такое Skills?](#что-такое-skills)
- [Зачем они нужны?](#зачем-они-нужны)
- [Как настраивать Skills?](#как-настраивать-skills)
- [Skills в вашем проекте](#skills-в-вашем-проекте)
- [Создание собственных skills](#создание-собственных-skills)

---

## Что такое Skills?

**Skills (навыки)** - это специализированные модули знаний и рабочих процессов, которые расширяют возможности Claude Code для конкретных задач и технологий.

Это как "экспертные консультанты" для определенных областей.

---

## Зачем они нужны?

### Проблема
Claude имеет общие знания, но они могут быть устаревшими или недостаточно глубокими для специфических инструментов и фреймворков, которые часто обновляются.

### Решение
Skills предоставляют:

- ✅ **Актуальную документацию** (обновляется независимо от модели)
- ✅ **Проверенные best practices** для конкретных инструментов
- ✅ **Готовые рабочие процессы** (workflows)
- ✅ **Интеграцию с CLI и API** инструментов

---

## Как настраивать Skills?

### Установка через команду `/skills`

Просто вызовите команду `/skills` в Claude Code и выберите нужный skill из каталога.

### Структура в проекте

**Важно:** Skills в Claude Code хранятся в `.claude/`, а не в `.agents/`!

```
.claude/
├── skills/                    # ← Skills устанавливаются ЗДЕСЬ
│   └── langfuse/              # Установленный skill
│       ├── SKILL.md           # Основная документация
│       └── references/        # Дополнительные материалы
└── settings.local.json        # Локальные настройки Claude Code

.agents/
├── workflows/                 # Кастомные workflows
│   └── bug_fix_protocol.md
└── docs/                      # Документация проекта
    └── skills-guide.md        # Это руководство

skills-lock.json               # В корне проекта
```

### skills-lock.json

Этот файл фиксирует версии установленных skills (как `package-lock.json` для npm):

```json
{
  "version": 1,
  "skills": {
    "langfuse": {
      "source": "langfuse/skills",
      "sourceType": "github",
      "computedHash": "e3737720672a54ed664e0c8a313ac98ced1b3f8a9a7a6ddd83dea55978e2b9ce"
    }
  }
}
```

---

## Skills в вашем проекте

Ваш проект - это **AI-ассистент для Bitrix24 с LLM интеграцией**.

### 1. Langfuse skill ✅ (уже установлен)

**Зачем:**
Ваш проект использует OpenAI API (`assistant_loskutov/llm/openai_service.py`). Langfuse - это observability платформа для LLM приложений.

**Что даёт:**
- 📊 Трейсинг всех LLM запросов (промпты, ответы, токены, latency)
- 📈 Мониторинг качества ответов
- 🧪 A/B тестирование промптов
- 💰 Анализ стоимости API вызовов
- 🐛 Дебаг проблем с генерацией ответов

**Пример использования:**

```python
# Вместо прямого вызова OpenAI
response = openai.chat.completions.create(...)

# С Langfuse трейсингом
from langfuse.decorators import observe

@observe()
def generate_reply(message):
    response = openai.chat.completions.create(...)
    return response
```

### 2. Bug Fix Protocol ✅ (ваш workflow)

У вас уже есть `.agents/workflows/bug_fix_protocol.md` - это 8-шаговый протокол для систематического исправления багов.

**Философия:** Каждый баг в продакшене - это два провала:
1. Дефект в коде
2. Дефект в системе тестирования, которая его пропустила

### 3. Потенциально полезные skills

#### PostgreSQL/Database skills
- У вас есть Alembic миграции и SQLAlchemy модели
- Skill мог бы помочь с оптимизацией запросов, индексами, миграциями

#### FastAPI/API skills
- Ваш проект использует FastAPI (`assistant_loskutov/api/routes.py`)
- Skill для best practices API дизайна, валидации, документации

#### Testing skills
- У вас много тестов (pytest)
- Skill для test coverage, property-based testing, мокирования

#### Bitrix24 integration skill (если бы существовал)
- Специфика работы с Bitrix24 API
- Паттерны для CRM интеграций

---

## Практический пример

### Как Claude использует ваш Langfuse skill

Когда вы попросите "добавить трейсинг в OpenAI сервис", Claude:

1. **Автоматически активирует** langfuse skill
2. **Получит актуальную документацию** (через curl к langfuse.com/llms.txt)
3. **Следует best practices** из skill (не полагается на память)
4. **Использует CLI** для настройки (npx langfuse-cli)
5. **Применит правильные паттерны** для вашего стека (Python + OpenAI)

---

## Создание собственных skills

Вы можете создать свои skills в `.claude/skills/`:

```markdown
---
name: bitrix24-integration
description: Best practices for Bitrix24 CRM integration
---

# Bitrix24 Integration Skill

## Webhook handling

[ваши паттерны]

## Rate limiting

[ваша логика]

## Error handling

[ваши стратегии]

## Common pitfalls

[типичные ошибки и решения]
```

### Структура custom skill

```
.claude/skills/bitrix24-integration/
├── SKILL.md              # Основная документация
└── references/
    ├── webhooks.md       # Детали по вебхукам
    ├── api-limits.md     # Лимиты API
    └── examples.md       # Примеры кода
```

---

## Резюме

**Skills = специализированные знания + актуальная документация + готовые workflows**

### В вашем проекте:

| Skill | Статус | Назначение |
|-------|--------|------------|
| Langfuse | ✅ Установлен | Observability для LLM вызовов |
| Bug Fix Protocol | ✅ Есть | Систематическое исправление багов |
| PostgreSQL | 💡 Рекомендуется | Оптимизация БД |
| FastAPI | 💡 Рекомендуется | Best practices API |
| Testing | 💡 Рекомендуется | Улучшение тестов |

---

## Полезные команды

```bash
# Открыть каталог skills
/skills

# Посмотреть установленные skills
cat skills-lock.json

# Посмотреть документацию skill
cat .claude/skills/langfuse/SKILL.md

# Создать свой skill
mkdir -p .claude/skills/my-skill
```

---

**Это делает Claude Code более эффективным экспертом именно для вашего стека технологий.**
