"""API router kayıtları."""

from rag_assistant.api.routers.chat import router as chat_router
from rag_assistant.api.routers.chats import router as chats_router
from rag_assistant.api.routers.connectors import router as connectors_router
from rag_assistant.api.routers.documents import router as documents_router
from rag_assistant.api.routers.feedback import router as feedback_router
from rag_assistant.api.routers.health import router as health_router
from rag_assistant.api.routers.planner import router as planner_router

ALL_API_ROUTERS = (
    health_router,
    documents_router,
    chat_router,
    chats_router,
    feedback_router,
    connectors_router,
    planner_router,
)

__all__ = [
    "ALL_API_ROUTERS",
    "chat_router",
    "chats_router",
    "connectors_router",
    "documents_router",
    "feedback_router",
    "health_router",
    "planner_router",
]
