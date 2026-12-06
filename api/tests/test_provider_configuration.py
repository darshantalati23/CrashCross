"""Provider configuration: bring-your-own-key stays off unless the owner turns it on, and nothing reaches a provider
without the user's consent for that question.

The repository configuration (render.yaml and the code default) is checked here. The live Render environment is a
dashboard setting the owner controls, so it is verified after deployment through /api/health (see docs/DEPLOYMENT.md).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import settings

from test_api import FakeClient, _fake, client, upload

API_DIR = Path(__file__).resolve().parents[1]
QUESTION = "Which region is trending upward?"  # the local planner declines it, so only a provider could answer


def test_code_default_and_blueprint_disable_byok():
    # A fresh interpreter with the variable unset: the safe default must not depend on this test run's environment.
    env = {key: value for key, value in __import__("os").environ.items() if key != "ALLOW_BYOK"}
    shown = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); from app.config import settings; print(settings.allow_byok)"],
                           cwd=API_DIR, env=env, capture_output=True, text=True, check=True)
    assert shown.stdout.strip() == "False"
    blueprint = (API_DIR.parent / "render.yaml").read_text(encoding="utf-8")
    assert '- key: ALLOW_BYOK\n        value: "false"' in blueprint
    assert "- key: DEFAULT_PROVIDER\n        value: groq" in blueprint
    assert "GROQ_API_KEY\n        sync: false" in blueprint  # the secret is set in the dashboard, never in the file


@pytest.mark.parametrize("enabled", [False, True])
def test_health_reports_the_actual_byok_setting(monkeypatch, enabled):
    monkeypatch.setitem(settings.__dict__, "allow_byok", enabled)
    assert client.get("/api/health").json()["ai"]["byok_allowed"] is enabled


def test_client_keys_are_refused_before_any_provider_is_contacted(monkeypatch):
    fake = _fake(monkeypatch, ['{"type": "decline", "message": "x"}'])
    monkeypatch.setitem(settings.__dict__, "allow_byok", False)
    sid = upload().json()["session_id"]
    for provider in (None, "groq", "anthropic"):
        headers = {"X-LLM-Api-Key": "sk-client-supplied-key", **({"X-LLM-Provider": provider} if provider else {})}
        chat = client.post(f"/api/sessions/{sid}/chat", json={"question": QUESTION, "allow_ai": True}, headers=headers)
        assert chat.status_code == 503 and "does not accept" in chat.json()["error"]["message"], provider
        assert client.post("/api/models", headers=headers).status_code == 503
    assert fake.messages.calls == []  # not even the server-managed key was used as a substitute


def test_server_managed_provider_runs_only_after_consent(monkeypatch):
    fake = _fake(monkeypatch, [json.dumps({"type": "decline", "message": "Not an approved operation."})])
    monkeypatch.setitem(settings.__dict__, "allow_byok", False)
    sid = upload().json()["session_id"]
    # No consent (the default) and explicit refusal both stay local.
    client.post(f"/api/sessions/{sid}/chat", json={"question": QUESTION})
    client.post(f"/api/sessions/{sid}/chat", json={"question": QUESTION, "allow_ai": False})
    assert fake.messages.calls == []
    reply = client.post(f"/api/sessions/{sid}/chat", json={"question": QUESTION, "allow_ai": True})
    assert reply.status_code == 200
    assert len(fake.messages.calls) == 1


def test_consent_is_per_request_so_a_new_dataset_never_inherits_it(monkeypatch):
    fake = _fake(monkeypatch, [json.dumps({"type": "decline", "message": "Not an approved operation."})] * 2)
    first = upload().json()["session_id"]
    client.post(f"/api/sessions/{first}/chat", json={"question": QUESTION, "allow_ai": True})
    assert len(fake.messages.calls) == 1
    second = upload().json()["session_id"]  # a different dataset session; the first one's consent is not carried over
    client.post(f"/api/sessions/{second}/chat", json={"question": QUESTION})
    assert len(fake.messages.calls) == 1


def test_interpretation_is_a_separate_consent(monkeypatch):
    fake = _fake(monkeypatch, [json.dumps({"type": "plan", "operation": "group_aggregate",
                                           "params": {"group_by": "region", "target": "units", "agg": "sum"}}), "A reading."])
    sid = upload().json()["session_id"]
    reply = client.post(f"/api/sessions/{sid}/chat", json={"question": QUESTION, "allow_ai": True, "interpret": False}).json()
    assert reply["type"] == "answer"
    planning_only = len(fake.messages.calls)
    assert planning_only == 1  # the plan was sent; the results were not sent for a written reading
