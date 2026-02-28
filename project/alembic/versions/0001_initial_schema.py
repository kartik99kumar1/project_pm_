"""Initial schema

Revision ID: 0001
Revises:
Create Date: 2026-03-01 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Extensions ──────────────────────────────────────────
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    # ── Enum Types ──────────────────────────────────────────
    user_role = sa.Enum("USER", "EXPERT", "ADMIN", name="user_role", create_type=True)
    availability = sa.Enum("AVAILABLE", "BUSY", "OFFLINE", name="availability_status", create_type=True)
    sub_type = sa.Enum("GITHUB_URL", "ZIP", "SNIPPET", "SINGLE_FILE", name="submission_type", create_type=True)
    sol_status = sa.Enum(
        "RECEIVED", "VALIDATING", "FAILED_VALIDATION",
        "PENDING_EXPERT_REVIEW", "REJECTED", "APPROVED", "PUSH_FAILED",
        name="solution_status", create_type=True,
    )
    vjob_status = sa.Enum("PENDING", "RUNNING", "SUCCEEDED", "FAILED", name="validation_job_status", create_type=True)
    rev_decision = sa.Enum("ACCEPT", "REJECT", name="review_decision", create_type=True)

    # ── users ───────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", user_role, nullable=False, server_default="USER"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # ── refresh_tokens ──────────────────────────────────────
    op.create_table(
        "refresh_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(256), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"])

    # ── experts ─────────────────────────────────────────────
    op.create_table(
        "experts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("domains", ARRAY(sa.String), nullable=False, server_default="{}"),
        sa.Column("availability_status", availability, nullable=False, server_default="AVAILABLE"),
        sa.Column("max_pending", sa.Integer(), nullable=False, server_default=sa.text("5")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_experts_user_id"),
    )

    # ── solutions ───────────────────────────────────────────
    op.create_table(
        "solutions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("submitted_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("submission_type", sub_type, nullable=False),
        sa.Column("domain", sa.String(200), nullable=False),
        sa.Column("status", sol_status, nullable=False, server_default="RECEIVED"),
        sa.Column("similarity_score", sa.Float(), nullable=True),
        sa.Column("matched_solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assigned_expert_id", UUID(as_uuid=True), sa.ForeignKey("experts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("validation_report_json", JSONB(), nullable=True),
        sa.Column("execution_report_json", JSONB(), nullable=True),
        sa.Column("central_repo_path", sa.String(1000), nullable=True),
        sa.Column("central_repo_url", sa.String(1000), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_solutions_status", "solutions", ["status"])
    op.create_index("ix_solutions_domain", "solutions", ["domain"])
    op.create_index("ix_solutions_created_at", "solutions", ["created_at"])

    # FTS column + index
    op.execute("ALTER TABLE solutions ADD COLUMN search_vector tsvector;")
    op.execute("""
        CREATE INDEX ix_solutions_fts ON solutions USING gin(search_vector);
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION solutions_search_vector_update() RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('english', coalesce(NEW.title, '')), 'A') ||
                setweight(to_tsvector('english', coalesce(NEW.description, '')), 'B') ||
                setweight(to_tsvector('english', coalesce(NEW.domain, '')), 'C');
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_solutions_search_vector
        BEFORE INSERT OR UPDATE ON solutions
        FOR EACH ROW EXECUTE FUNCTION solutions_search_vector_update();
    """)

    # ── solution_files ──────────────────────────────────────
    op.create_table(
        "solution_files",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("path", sa.String(1000), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── embeddings ──────────────────────────────────────────
    op.create_table(
        "embeddings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("ALTER TABLE embeddings ADD COLUMN vector vector(3072);")
    # HNSW index – better recall & query speed than ivfflat for <1M vectors
    op.execute("""
        CREATE INDEX ix_embeddings_vector_hnsw
        ON embeddings USING hnsw (vector vector_cosine_ops)
        WITH (m = 16, ef_construction = 64);
    """)

    # ── solution_graph ──────────────────────────────────────
    op.create_table(
        "solution_graph",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("language", sa.String(100), nullable=True),
        sa.Column("framework", sa.String(200), nullable=True),
        sa.Column("dependencies", JSONB(), nullable=True),
        sa.Column("tags", ARRAY(sa.String), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("solution_id", name="uq_solution_graph_solution_id"),
    )

    # ── validation_jobs ─────────────────────────────────────
    op.create_table(
        "validation_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", vjob_status, nullable=False, server_default="PENDING"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retries_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("logs_json", JSONB(), nullable=True),
    )

    # ── expert_reviews ──────────────────────────────────────
    op.create_table(
        "expert_reviews",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("solution_id", UUID(as_uuid=True), sa.ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expert_id", UUID(as_uuid=True), sa.ForeignKey("experts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("decision", rev_decision, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── audit_logs ──────────────────────────────────────────
    op.create_table(
        "audit_logs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("actor_user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(200), nullable=False),
        sa.Column("entity_type", sa.String(100), nullable=False),
        sa.Column("entity_id", sa.String(100), nullable=True),
        sa.Column("metadata_json", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])

    # ── notifications ───────────────────────────────────────
    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    tables = [
        "notifications", "audit_logs", "expert_reviews",
        "validation_jobs", "solution_graph", "embeddings",
        "solution_files", "solutions", "experts",
        "refresh_tokens", "users",
    ]
    op.execute("DROP TRIGGER IF EXISTS trg_solutions_search_vector ON solutions;")
    op.execute("DROP FUNCTION IF EXISTS solutions_search_vector_update();")
    for t in tables:
        op.drop_table(t)

    for enum_name in [
        "user_role", "availability_status", "submission_type",
        "solution_status", "validation_job_status", "review_decision",
    ]:
        op.execute(f"DROP TYPE IF EXISTS {enum_name};")
