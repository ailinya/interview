from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(
        String(2000), default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_knowledge_bases_owner_name"),
        Index(
            "ix_knowledge_bases_owner_created", "owner_id", created_at.desc(), id.desc()
        ),
    )


class Folder(Base):
    __tablename__ = "folders"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    knowledge_base_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="RESTRICT")
    )
    parent_folder_id: Mapped[UUID | None] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("knowledge_base_id", "id", name="uq_folders_base_id"),
        UniqueConstraint(
            "knowledge_base_id",
            "parent_folder_id",
            "name",
            name="uq_folders_sibling_name",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ("knowledge_base_id", "parent_folder_id"),
            ("folders.knowledge_base_id", "folders.id"),
            name="fk_folders_parent_in_base",
            ondelete="RESTRICT",
        ),
    )
