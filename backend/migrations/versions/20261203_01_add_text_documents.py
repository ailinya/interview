"""Allow plain text documents in the knowledge base."""

from alembic import op

revision = "20261203_01"
down_revision = "20261202_03"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_documents_kind", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_kind",
        "documents",
        "kind IN ('pdf', 'word', 'powerpoint', 'markdown', 'text', 'video')",
    )


def downgrade():
    op.drop_constraint("ck_documents_kind", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_kind",
        "documents",
        "kind IN ('pdf', 'word', 'powerpoint', 'markdown', 'video')",
    )
