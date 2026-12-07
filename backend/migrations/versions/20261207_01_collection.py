"""Persist P2 collection tasks, candidate progress, materials and tool history."""

from alembic import op
import sqlalchemy as sa

revision = "20261207_01"
down_revision = "20261203_01"
branch_labels = None
depends_on = None


def _checkpoint_schema(action: str) -> None:
    op.execute(f"""
        DO $migration$
        DECLARE target text;
        BEGIN
            target := CASE current_schema() WHEN 'public' THEN 'langgraph'
                           ELSE 'langgraph_' || md5(current_schema()) END;
            EXECUTE format('{action}', target);
        END
        $migration$;
    """)


def upgrade() -> None:
    # The default deployment migrates this schema before the worker starts.
    # Schema-scoped databases provision their dedicated namespace when first used.
    op.execute("""
        DO $migration$
        BEGIN
            IF current_schema() = 'public' THEN
                CREATE SCHEMA langgraph;
            END IF;
        END
        $migration$;
    """)
    op.create_table('collected_materials',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('url_key', sa.String(length=64), nullable=False),
        sa.Column('source_url', sa.Text(), nullable=False),
        sa.Column('source_name', sa.String(length=255), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('body_text', sa.Text(), nullable=False),
        sa.Column('tags', sa.JSON(), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('collected_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('favorite', sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'owner_id', name='uq_collected_materials_id_owner'),
        sa.UniqueConstraint('owner_id', 'url_key', name='uq_collected_materials_owner_url')
    )
    op.create_index('ix_collected_materials_owner_collected', 'collected_materials', ['owner_id', 'collected_at', 'id'], unique=False)
    op.create_table('collection_tasks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('job_id', sa.Uuid(), nullable=False),
        sa.Column('input', sa.JSON(), nullable=False),
        sa.Column('result_status', sa.String(length=16), nullable=True),
        sa.Column('material_count', sa.Integer(), nullable=False),
        sa.Column('failed_source_count', sa.Integer(), nullable=False),
        sa.Column('tool_sequence', sa.Integer(), nullable=False),
        sa.Column('retryable', sa.Boolean(), nullable=False),
        sa.Column('coverage_gaps', sa.JSON(), nullable=False),
        sa.Column('planning_failure', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('finalized_attempt', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("result_status IN ('complete', 'partial', 'empty')", name='ck_collection_tasks_result'),
        sa.CheckConstraint('material_count >= 0 AND failed_source_count >= 0 AND tool_sequence >= 0', name='ck_collection_tasks_counts'),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'owner_id', name='uq_collection_tasks_id_owner'),
        sa.UniqueConstraint('job_id')
    )
    op.create_index('ix_collection_tasks_owner_created', 'collection_tasks', ['owner_id', 'created_at', 'id'], unique=False)
    op.create_table('collection_candidates',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('url_key', sa.String(length=64), nullable=False),
        sa.Column('normalized_url', sa.Text(), nullable=False),
        sa.Column('source_url', sa.Text(), nullable=False),
        sa.Column('source_name', sa.String(length=255), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=True),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('search_queries', sa.JSON(), nullable=False),
        sa.Column('body_text', sa.Text(), nullable=True),
        sa.Column('body_key', sa.String(length=64), nullable=True),
        sa.Column('fetch_failure', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('fetch_attempt', sa.Integer(), nullable=True),
        sa.Column('fetch_count', sa.Integer(), nullable=False),
        sa.Column('screen_failure', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('screen_result', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('screen_attempt', sa.Integer(), nullable=True),
        sa.Column('screen_count', sa.Integer(), nullable=False),
        sa.Column('selected', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['task_id'], ['collection_tasks.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('task_id', 'url_key', name='uq_collection_candidates_task_url')
    )
    op.create_table('collection_searches',
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('query_key', sa.String(length=300), nullable=False),
        sa.Column('query', sa.String(length=300), nullable=False),
        sa.Column('result', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('failure', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('last_attempt', sa.Integer(), nullable=True),
        sa.Column('call_count', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['task_id'], ['collection_tasks.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('task_id', 'query_key')
    )
    op.create_table('collection_task_materials',
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('material_id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['material_id', 'owner_id'], ['collected_materials.id', 'collected_materials.owner_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['task_id', 'owner_id'], ['collection_tasks.id', 'collection_tasks.owner_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('task_id', 'material_id')
    )
    op.create_table('collection_tool_calls',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('tool_name', sa.String(length=120), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('elapsed_ms', sa.Integer(), nullable=True),
        sa.Column('source_url', sa.Text(), nullable=True),
        sa.Column('summary', sa.String(length=2000), nullable=True),
        sa.Column('failure', sa.JSON(none_as_null=True), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed') AND sequence > 0 AND elapsed_ms >= 0", name='ck_collection_tool_calls_state'),
        sa.ForeignKeyConstraint(['task_id'], ['collection_tasks.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('task_id', 'sequence', name='uq_collection_tool_calls_task_sequence')
    )


def downgrade() -> None:
    op.drop_table("collection_tool_calls")
    op.drop_table("collection_task_materials")
    op.drop_table("collection_searches")
    op.drop_table("collection_candidates")
    op.drop_table("collection_tasks")
    op.drop_table("collected_materials")
    _checkpoint_schema("DROP SCHEMA IF EXISTS %I CASCADE")
