from alembic import context
from sqlalchemy import create_engine, pool

from app.api import idempotency as idempotency_models  # noqa: F401
from app.core.config import get_settings
from app.infrastructure.database.base import Base
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.collection import models as collection_models  # noqa: F401
from app.modules.documents import models as document_models  # noqa: F401
from app.modules.interviews import models as interview_models  # noqa: F401
from app.modules.jobs import models as job_models  # noqa: F401
from app.modules.knowledge_base import models as knowledge_models  # noqa: F401
from app.modules.knowledge_chat import models as chat_models  # noqa: F401
from app.modules.organization import models as organization_models  # noqa: F401
from app.modules.question_generation import models as generation_models  # noqa: F401
from app.modules.recruitment import models as recruitment_models  # noqa: F401
from app.modules.saved_questions import models as question_models  # noqa: F401

database_url = get_settings().database_url
if not database_url:
    raise RuntimeError("请在仓库根目录 .env 或进程环境中设置 DATABASE_URL。")

if context.is_offline_mode():
    context.configure(
        url=database_url, target_metadata=Base.metadata, literal_binds=True,
        version_table_schema=context.config.attributes.get("version_table_schema"),
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                version_table_schema=context.config.attributes.get("version_table_schema"),
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
