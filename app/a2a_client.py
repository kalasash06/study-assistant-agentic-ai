import asyncio

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers.proto_helpers import get_data_parts, new_data_message
from a2a.types import Role, SendMessageRequest

from app.config import env


async def _ask(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=600) as http:
        client = await create_client(env("REVIEWER_URL", "http://localhost:9001"),
                                     ClientConfig(streaming=False, httpx_client=http))
        request = SendMessageRequest(message=new_data_message(payload, role=Role.ROLE_USER))
        async for response in client.send_message(request):
            if response.HasField("message"):
                return get_data_parts(response.message.parts)[0]
    raise RuntimeError("Reviewer returned no message")


def request_review(items: list[dict], passages: list[dict]) -> list[dict]:
    result = asyncio.run(_ask({"items": items, "passages": passages}))
    if "error" in result:
        raise RuntimeError(result["error"])
    return result["verdicts"]
