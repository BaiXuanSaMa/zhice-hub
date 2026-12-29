"""组织固定值班，独立于已发布排班。"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.create_table("quality_duties", sa.Column("org", sa.Text(), primary_key=True),
                    sa.Column("starts", sa.Text(), nullable=False),
                    sa.Column("ends", sa.Text(), nullable=False),
                    sa.Column("slots", sa.JSON(), nullable=False),
                    sa.Column("version", sa.Integer(), nullable=False))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM quality_duties")).scalar():
        raise RuntimeError("已有固定值班记录，请先保全")
    op.drop_table("quality_duties")
