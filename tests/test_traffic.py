from app.db import Base, get_engine, get_session_factory
from app.models import PageView
from app.traffic import device_of


def test_device_is_read_from_the_agent_string():
    assert device_of("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Mobile") == "phone"
    assert device_of("Mozilla/5.0 (iPad; CPU OS 17_0)") == "tablet"
    assert device_of("Googlebot/2.1") == "bot"
    assert device_of("Mozilla/5.0 (X11; Linux x86_64)") == "desktop"


def test_traffic_page_answers_on_the_demo(client):
    answer = client.get("/traffic")
    assert answer.status_code == 200
    assert "CardWatch traffic" in answer.text


def test_the_page_lists_the_refusals(client):
    Base.metadata.create_all(get_engine())
    client.get("/v1/cards")
    answer = client.get("/traffic")
    assert answer.status_code == 200
    assert "Refused calls in 7 days" in answer.text


def test_a_keyed_page_hides_from_a_plain_visit(client, monkeypatch):
    from app.config import get_settings, reset_settings_cache

    monkeypatch.setenv("TRAFFIC_KEY", "only-me-2026")
    reset_settings_cache()
    assert client.get("/traffic").status_code == 404
    assert client.get("/traffic?key=wrong").status_code == 404
    assert client.get("/traffic?key=only-me-2026").status_code == 200
    monkeypatch.delenv("TRAFFIC_KEY")
    reset_settings_cache()
