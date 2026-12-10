from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.collection import router as collection_router
from app.api.v1.documents import router as documents_router
from app.api.v1.evaluations import router as evaluations_router
from app.api.v1.interviews import router as interviews_router
from app.api.v1.knowledge_bases import router as knowledge_router
from app.api.v1.knowledge_chat import router as chat_router
from app.api.v1.organization import router as organization_router
from app.api.v1.questions import router as questions_router
from app.api.v1.recruitment import router as recruitment_router
from app.api.v1.transcription import router as transcription_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(knowledge_router)
router.include_router(documents_router)
router.include_router(chat_router)
router.include_router(collection_router)
router.include_router(organization_router)
router.include_router(questions_router)
router.include_router(recruitment_router)
router.include_router(interviews_router)
router.include_router(transcription_router)
router.include_router(evaluations_router)


@router.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "ok"}
