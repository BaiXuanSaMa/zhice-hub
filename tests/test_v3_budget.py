from datetime import datetime, timezone, timedelta
from agent import budget, llm
from config import settings


def test_budget_rollover(db_engine):
    start = datetime(2026,12,31,15,55,tzinfo=timezone.utc)
    assert not budget.reserve(0, now=start)
    assert all(budget.reserve(100,now=start) for _ in range(6))
    assert not budget.reserve(1, now=start)
    assert budget.reserve(2400,now=start+timedelta(minutes=1))
    assert not budget.reserve(1,now=start+timedelta(minutes=2))
    assert budget.reserve(3000,now=start+timedelta(minutes=5))


def test_explicit_opt_in(monkeypatch):
    monkeypatch.setattr(settings,"LLM_API_KEY","synthetic")
    monkeypatch.setattr(settings,"_OFFLINE_SWITCH","off")
    monkeypatch.setattr(settings,"LLM_AUTHORIZED",False)
    monkeypatch.setattr(settings,"LLM_RESERVE_FEN",50)
    assert not settings.llm_available() and not settings.embedding_available()
    monkeypatch.setattr(settings,"LLM_AUTHORIZED",True)
    monkeypatch.setattr(settings,"LLM_BASE_URL","https://invalid.example")
    assert not settings.llm_available()


def test_mock_failure_never_reveals_prompt(monkeypatch,db_engine,caplog):
    class Stub:
        calls = 0
        def invoke(self, messages):
            self.calls += 1
            raise ValueError("synthetic-sensitive")
    stub = Stub()
    monkeypatch.setattr(llm, "get_model", lambda:stub)
    monkeypatch.setattr(llm, "LLM_RESERVE_FEN", 3000)
    assert llm.chat([]) is None
    assert "synthetic-sensitive" not in llm.last_error()+caplog.text
    assert llm.chat([]) is None and stub.calls == 1
