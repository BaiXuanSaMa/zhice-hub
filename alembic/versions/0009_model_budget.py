"""按月累计预留，不保存请求正文。"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"


def upgrade():
    op.create_table("model_budget",
        sa.Column("month", sa.Text(), primary_key=True),
        sa.Column("reserved", sa.Integer(), nullable=False),
        sa.Column("minute", sa.Integer(), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM model_budget")).scalar():
        raise RuntimeError("已有预算记录，须先保全")
    op.drop_table("model_budget")
