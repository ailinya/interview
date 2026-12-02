from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.documents import router as documents_router
from app.api.v1.knowledge_bases import router as knowledge_router
from app.api.v1.knowledge_chat import router as chat_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(knowledge_router)
router.include_router(documents_router)
router.include_router(chat_router)


@router.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "ok"}
