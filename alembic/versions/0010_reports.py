"""部门报送批次和年度成果编号。"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"


def upgrade():
    op.create_table("report_batches",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("created", sa.Text(), nullable=False),
        sa.Column("submitted", sa.Text()),
        sa.Column("previous", sa.Text()),
        sa.Column("open_scope", sa.Text(), unique=True),
        sa.Column("items", sa.JSON(), nullable=False))
    op.create_table("report_item_locks",
        sa.Column("item_key", sa.Text(), primary_key=True),
        sa.Column("batch", sa.Text(), sa.ForeignKey("report_batches.id"), nullable=False))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM report_batches")).scalar():
        raise RuntimeError("已有报送记录，请先保全")
    op.drop_table("report_item_locks")
    op.drop_table("report_batches")
