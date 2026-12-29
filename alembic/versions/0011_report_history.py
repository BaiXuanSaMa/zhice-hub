"""保留部门接手前经办人及已报批次版本。"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"

columns = ("original_owner", "replaces", "superseded_by", "correction_reason")


def upgrade():
    for name in columns:
        op.add_column("report_batches", sa.Column(name, sa.Text(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM report_batches WHERE original_owner IS NOT NULL OR replaces IS NOT NULL"
    )).scalar():
        raise RuntimeError("已有交接或更正记录，请先保全")
    with op.batch_alter_table("report_batches") as batch:
        for name in columns:
            batch.drop_column(name)
