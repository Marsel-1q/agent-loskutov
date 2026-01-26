from __future__ import annotations

import httpx

from assistant_loskutov.kb.service import KnowledgeBaseService


def test_kb_service_parses_public_csv_sheets_and_caches():
    call_count: dict[str, int] = {"count": 0}

    csv_by_sheet = {
        "Цены": "предмет,текст цены\nИстория ЕГЭ,Один урок 700 р.\n",
        "Расписание": "предмет,день недели,время,формат\nИстория,Пн,18:00,онлайн\n",
        "Шаблоны сообщений": "источник,тип,текст\nwhatsapp,первый контакт,Здравствуйте!\n",
        "faq": "вопрос,ответ\nКак проходит урок?,Онлайн в Zoom.\n",
        "Ссылки на ВК": "предмет,ссылка на вк\nИстория,https://vk.com/test\n",
        "guide": "правило\nВсегда отвечать на Вы\n",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["count"] += 1
        sheet = request.url.params.get("sheet")
        content = csv_by_sheet.get(sheet or "", "")
        return httpx.Response(200, text=content)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = KnowledgeBaseService("spreadsheet-id", ttl_seconds=3600, client=client)

    snapshot1 = service.get_snapshot()
    assert snapshot1.tariffs[0].kind == "История ЕГЭ"
    assert snapshot1.prices[0].price_text == "Один урок 700 р."
    assert snapshot1.schedule[0].subject == "История"
    assert snapshot1.templates["whatsapp"]["первый контакт"] == "Здравствуйте!"
    assert snapshot1.faq[0].answer == "Онлайн в Zoom."
    assert snapshot1.vk_links["история"] == "https://vk.com/test"

    snapshot2 = service.get_snapshot()
    assert snapshot2 is snapshot1
    assert call_count["count"] == 6  # 6 sheets: Цены, Расписание, Шаблоны, faq, Ссылки на ВК, guide


def test_kb_service_parses_tariffs_matrix_format():
    csv_by_sheet = {
        "Цены": 'ОГЭ ЦЕНЫ,,\nИстория,Русский,Английский\n1500р час,1500р час,1000р час\n',
        "Расписание": "",
        "Шаблоны сообщений": "",
        "faq": "",
        "Ссылки на ВК": "",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        sheet = request.url.params.get("sheet")
        return httpx.Response(200, text=csv_by_sheet.get(sheet or "", ""))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = KnowledgeBaseService("spreadsheet-id", ttl_seconds=0, client=client)

    snapshot = service.get_snapshot()
    assert len(snapshot.tariffs) == 3
    assert snapshot.tariffs[0].exam_type == "ОГЭ"
    assert snapshot.tariffs[0].subject == "История"
    assert snapshot.tariffs[0].price_per_lesson == "1500р час"


def test_kb_service_parses_trial_schedule_with_slots_column():
    csv_by_sheet = {
        "Цены": "предмет,текст цены\nИстория ЕГЭ,Один урок 700 р.\n",
        "Расписание": 'предмет,расписание уроков\nИстория,"10:30, 11:10, 13:30, 17:00"\n',
        "Шаблоны сообщений": "",
        "faq": "",
        "Ссылки на ВК": "",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        sheet = request.url.params.get("sheet")
        return httpx.Response(200, text=csv_by_sheet.get(sheet or "", ""))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = KnowledgeBaseService("spreadsheet-id", ttl_seconds=0, client=client)

    snapshot = service.get_snapshot()
    assert snapshot.schedule[0].subject == "История"
    assert "10:30" in (snapshot.schedule[0].time or "")
