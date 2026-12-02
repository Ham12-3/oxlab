import httpx
import pytest
from pydantic import SecretStr

from relay.config import Settings
from relay.scraper import parsers


async def test_copilot_tool_result(
    monkeypatch: pytest.MonkeyPatch, test_settings: Settings
) -> None:
    entry = {"title": "Test book", "price": "3.50", "currency": "GBP"}

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "fake"
        return httpx.Response(
            200,
            json={
                "content": [{"type": "tool_use", "name": "catalog", "input": {"books": [entry]}}]
            },
        )

    mock = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: mock)
    monkeypatch.setattr(
        parsers,
        "get_settings",
        lambda: test_settings.model_copy(update={"anthropic_api_key": SecretStr("fake")}),
    )
    assert await parsers.copilot("<article>Test book</article>") == [entry]
