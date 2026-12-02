"""Read search results from Exa's public web search tool."""

import json
import re

import httpx
from fastapi import HTTPException

URL = "https://mcp.exa.ai/mcp"
_RESULT = re.compile(r"^Title: ([^\n]+)\nURL: (https?://\S+)[ \t]*$", re.MULTILINE)


async def search_exa(client: httpx.AsyncClient, phrase: str) -> list[dict[str, str]]:
    response = await client.post(
        URL,
        headers={"Accept": "application/json, text/event-stream"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "web_search_exa",
                "arguments": {
                    "query": phrase,
                    "numResults": 8,
                    "objective": (
                        "Find websites matching the user's phrase, prioritizing official "
                        "product homepages and descriptions."
                    ),
                },
            },
        },
    )
    if response.status_code == 429:
        raise HTTPException(429, "Exa has reached its free search limit. Try again later.")
    if response.status_code != 200:
        raise HTTPException(502, f"Exa returned HTTP {response.status_code}.")

    try:
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            # Ignore progress notifications and match the reply to this call.
            messages = (
                json.loads(line[5:])
                for line in response.text.splitlines()
                if line.startswith("data:")
            )
            reply = next(message for message in messages if message.get("id") == 1)
        else:
            reply = response.json()
        if "error" in reply or reply["result"].get("isError"):
            raise HTTPException(502, "Exa could not complete the search. Try again later.")
        blocks = reply["result"]["content"]
        if not isinstance(blocks, list):
            raise ValueError
        records = []
        for block in blocks:
            if block.get("type") != "text":
                continue
            body = block["text"].replace("\r\n", "\n")
            matches = list(_RESULT.finditer(body))
            if not matches and body.strip() and not body.strip().lower().startswith("no results"):
                raise ValueError
            for index, match in enumerate(matches):
                end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
                detail = body[match.end() : end]
                marker = re.search(r"^(?:Highlights|Text):\s*", detail, re.MULTILINE)
                snippet = " ".join(detail[marker.end() :].split()) if marker else ""
                records.append({"title": match[1], "url": match[2], "content": snippet[:350]})
        return records
    except (AttributeError, KeyError, StopIteration, TypeError, ValueError) as exc:
        raise HTTPException(502, "Exa returned an unreadable search response.") from exc
