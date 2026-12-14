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
