"""Opt-in live smoke test. Uses only synthetic data and reads the ignored api/.env."""

import asyncio
import json
import logging
import sys
from io import BytesIO
from pathlib import Path
from time import perf_counter

import httpx
from dotenv import load_dotenv

API_DIR = Path(__file__).resolve().parents[1]
load_dotenv(API_DIR / ".env")
sys.path.insert(0, str(API_DIR))

from app import providers
from app.config import settings
from app.main import app

DATA = b"Region,Revenue\nEast,4\nEast,6\nWest,100\n"


class CountingTransport(httpx.AsyncHTTPTransport):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def handle_async_request(self, request):
        self.calls.append({"method": request.method, "path": request.url.path})
        response = await super().handle_async_request(request)
        self.calls[-1]["status"] = response.status_code
        if "--debug-provider" in sys.argv and request.method == "POST" and response.is_success:
            await response.aread()
            print("Synthetic completion:", response.json()["choices"][0]["message"].get("content"))
        return response

    async def aclose(self):
        # Provider creates a client per request. Close the shared smoke-test transport at the end.
        pass


async def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not settings.server_key("groq"):
        raise SystemExit("Set GROQ_API_KEY in api/.env to run this opt-in test.")
    transport = CountingTransport()
    providers._transport = transport
    headers = {"X-LLM-Provider": "groq", "X-LLM-Model": "auto"}
    started = perf_counter()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            upload = await client.post("/api/sessions", files={"file": ("synthetic.csv", BytesIO(DATA))})
            path = "/api/sessions/" + upload.json()["session_id"]
            check = await client.post("/api/models", headers=headers)
            chat = await client.post(path + "/chat", headers=headers, json={
                "question": "For records where Region equals East, what was the combined Revenue?",
                "allow_ai": True,
            })
            await client.delete(path)
        body = chat.json()
        print(json.dumps({"check_status": check.status_code, "check": check.json(), "chat_status": chat.status_code,
                          "answer": body.get("explanation") or body.get("error") or body.get("message"),
                          "plan": body.get("plan"), "provider_calls": transport.calls,
                          "elapsed_seconds": round(perf_counter() - started, 2)}))
        assert check.is_success and chat.is_success and body["provider"] == "groq"
        assert body["result"]["table"]["rows"][0]["value"] == 10
    finally:
        await httpx.AsyncHTTPTransport.aclose(transport)


if __name__ == "__main__":
    asyncio.run(main())
