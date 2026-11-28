import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture(autouse=True)
def fresh_env(tmp_path, monkeypatch):
    db = tmp_path / "test_helpdesk.db"
    monkeypatch.setenv("HELPDESK_DB", str(db))
    monkeypatch.setenv("LLM_DISABLED", "1")
    # isolate from a developer's .env (loaded by app.llm at import)
    for _v in ("LLM_API_KEY", "LLM_PROVIDER", "LLM_BASE_URL", "LLM_MODEL", "NIM_API_KEY",
               "OPENAI_API_KEY", "GOOGLE_API_KEY", "OLLAMA_BASE_URL"):
        monkeypatch.delenv(_v, raising=False)
    from app import store, tickets
    store.init_db()
    tickets.reset()
    yield db
    tickets.reset()


@pytest.fixture
def db_path(fresh_env):
    return fresh_env


@pytest.fixture
def client(fresh_env):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
