from __future__ import annotations

from sqlalchemy import select

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.db.models import Message, ReplyJob
from assistant_loskutov.services.reply_scheduler_service import REPLY_JOB_PROCESSING


def test_bitrix_events_debounce_queues_messages_into_single_job(client, db_sessionmaker, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("REPLY_DEBOUNCE_ENABLED", "true")
    try:
        payload1 = {
            "openline_chat_id": "chat-debounce-1",
            "external_message_id": "deb-msg-1",
            "text": "Здравствуйте",
            "source": "whatsapp",
        }
        response1 = client.post("/bitrix/events", json=payload1)
        assert response1.status_code == 200
        body1 = response1.json()
        assert body1["status"] == "ok"
        assert body1["queued"] is True
        assert body1["reply_job_id"]
        assert body1["draft_text"] is None
        first_job_id = body1["reply_job_id"]

        payload2 = {
            "openline_chat_id": "chat-debounce-1",
            "external_message_id": "deb-msg-2",
            "text": "по ОГЭ математика",
            "source": "whatsapp",
        }
        response2 = client.post("/bitrix/events", json=payload2)
        assert response2.status_code == 200
        body2 = response2.json()
        assert body2["status"] == "ok"
        assert body2["queued"] is True
        assert body2["reply_job_id"] == first_job_id

        with db_sessionmaker() as db:
            job = db.scalar(select(ReplyJob).where(ReplyJob.id == first_job_id).limit(1))
            assert job is not None
            assert job.message_count == 2
            assert job.due_at is not None

            inbound = db.scalars(
                select(Message)
                .where(Message.reply_job_id == first_job_id, Message.direction == "in")
                .order_by(Message.created_at.asc())
            ).all()
            assert len(inbound) == 2
    finally:
        get_settings.cache_clear()


def test_bitrix_events_debounce_creates_new_job_when_previous_is_processing(client, db_sessionmaker, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("REPLY_DEBOUNCE_ENABLED", "true")
    try:
        first = client.post(
            "/bitrix/events",
            json={
                "openline_chat_id": "chat-debounce-2",
                "external_message_id": "deb2-msg-1",
                "text": "Здравствуйте",
            },
        )
        assert first.status_code == 200
        first_job_id = first.json()["reply_job_id"]
        assert first_job_id

        with db_sessionmaker() as db:
            job = db.scalar(select(ReplyJob).where(ReplyJob.id == first_job_id).limit(1))
            assert job is not None
            job.status = REPLY_JOB_PROCESSING
            db.commit()

        second = client.post(
            "/bitrix/events",
            json={
                "openline_chat_id": "chat-debounce-2",
                "external_message_id": "deb2-msg-2",
                "text": "по ОГЭ",
            },
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["queued"] is True
        second_job_id = second_body["reply_job_id"]
        assert second_job_id
        assert second_job_id != first_job_id

        with db_sessionmaker() as db:
            jobs = db.scalars(
                select(ReplyJob).order_by(ReplyJob.created_at.asc())
            ).all()
            assert len(jobs) == 2
    finally:
        get_settings.cache_clear()
