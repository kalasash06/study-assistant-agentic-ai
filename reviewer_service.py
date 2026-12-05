"""Accuracy Reviewer as a separate A2A agent process:  python reviewer_service.py"""
import asyncio
from urllib.parse import urlparse

import uvicorn
from a2a.helpers.proto_helpers import get_data_parts, new_data_message
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from starlette.applications import Starlette

from app.config import env
from app.reviewer import review

URL = env("REVIEWER_URL", "http://localhost:9001")


class ReviewerExecutor(AgentExecutor):
    async def execute(self, context, event_queue):
        try:
            [payload] = get_data_parts(context.message.parts)
            verdicts = await asyncio.to_thread(review, payload["items"], payload["passages"])
            result = {"verdicts": verdicts}
        except Exception as exc:  # report to the caller, which escalates to the teacher
            result = {"error": f"{type(exc).__name__}: {exc}"}
        await event_queue.enqueue_event(new_data_message(result))

    async def cancel(self, context, event_queue):
        raise NotImplementedError("Reviews cannot be cancelled")


card = AgentCard(
    name="Accuracy Reviewer",
    description="Checks study notes and quiz answers against supplied course passages.",
    version="1.0.0",
    supported_interfaces=[AgentInterface(url=URL, protocol_binding="JSONRPC", protocol_version="1.0")],
    capabilities=AgentCapabilities(streaming=False),
    default_input_modes=["application/json"],
    default_output_modes=["application/json"],
    skills=[AgentSkill(id="review", name="Review for accuracy", tags=["education", "fact-check"],
                       description="Verdict per item: supported, unsupported or conflict.")],
)
handler = DefaultRequestHandler(agent_executor=ReviewerExecutor(), task_store=InMemoryTaskStore(),
                                agent_card=card)
app = Starlette(routes=create_agent_card_routes(card) + create_jsonrpc_routes(handler, "/"))

if __name__ == "__main__":
    u = urlparse(URL)
    uvicorn.run(app, host=u.hostname, port=u.port or 9001)
