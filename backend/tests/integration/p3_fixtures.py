from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.jobs.service import enqueue
from app.modules.question_generation.models import QuestionGeneration
from app.modules.question_generation.service import JOB_KIND, PROMPT_VERSION


async def seed_legacy_generation(engine, client, source, count):
    """Create a pre-upgrade task for history and downstream interview tests."""
    owner = (await client.get("auth/me")).json()
    configuration = {"source": source, "count": count, "difficulty": "medium",
                     "role": "", "focus": "", "instructions": ""}
    with Session(engine) as db, db.begin():
        job = enqueue(db, owner_id=UUID(owner["id"]), kind=JOB_KIND, payload={}, stage="queued")
        db.add(QuestionGeneration(id=job.id, configuration=configuration,
                                  model=get_settings().qwen_chat_model, prompt_version=PROMPT_VERSION))
        return job.id
