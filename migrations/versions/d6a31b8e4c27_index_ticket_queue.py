"""add ticket indexes

Revision ID: d6a31b8e4c27
Revises: 559b36fffab2
Create Date: 2026-12-05 07:12:35.237234

"""
from alembic import op
import sqlalchemy as sa


revision = "d6a31b8e4c27"
down_revision = "559b36fffab2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_tickets_user_id", "tickets", ["user_id"])
    op.create_index(
        "ix_tickets_waiting",
        "tickets",
        ["service_id", "created_at"],
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index("ix_tickets_created_at", "tickets", ["created_at"])


def downgrade():
    op.drop_index("ix_tickets_created_at", table_name="tickets")
    op.drop_index("ix_tickets_waiting", table_name="tickets")
    op.drop_index("ix_tickets_user_id", table_name="tickets")
