"""质检组织与已发布排班。"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"


def upgrade():
    op.create_table("quality_members",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("org", sa.Text(), nullable=False),
        sa.Column("campuses", sa.JSON(), nullable=False))
    op.create_table("quality_weeks",
        sa.Column("org", sa.Text(), primary_key=True),
        sa.Column("monday", sa.Text(), primary_key=True),
        sa.Column("assignments", sa.JSON(), nullable=False),
        sa.Column("author", sa.Text(), sa.ForeignKey("users.id"), nullable=False))


def downgrade():
    for table in ("quality_members","quality_weeks"):
        if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM " + table)).scalar():
            raise RuntimeError("已有组织成员或排班，请先保全数据")
    op.drop_table("quality_weeks")
    op.drop_table("quality_members")
