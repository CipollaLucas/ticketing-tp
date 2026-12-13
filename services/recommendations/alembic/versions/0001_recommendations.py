"""Recommendations-owned data: customer preferences and durable event embeddings (design D6).

Event and customer UUIDs are opaque references to other services: no cross-service foreign key.
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision = "0001_recommendations"
down_revision = None
branch_labels = None
depends_on = None

EMBEDDING_DIMENSIONS = 768  # embeddinggemma:300m (ADR-0016)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "customer_preferences",
        sa.Column("customer_id", sa.Uuid(), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint('char_length("text") <= 500', name="preference_text_max_500"),
    )
    op.create_table(
        "event_embeddings",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("dims", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("event_id", "model", "content_sha256"),
    )


def downgrade() -> None:
    op.drop_table("event_embeddings")
    op.drop_table("customer_preferences")
    op.execute("DROP EXTENSION IF EXISTS vector")
