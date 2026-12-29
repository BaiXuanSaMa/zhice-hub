"""成果替换与独立部门授权。"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade():
    op.create_table("claim_replacements",
        sa.Column("new_id", sa.Integer(), sa.ForeignKey("workload_reviews.project_id"), primary_key=True),
        sa.Column("old_id", sa.Integer(), sa.ForeignKey("workload_reviews.project_id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False))
    op.create_table("report_grants",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("unit", sa.Text(), primary_key=True),
        sa.Column("form", sa.Text(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False))


def downgrade():
    for table in ("claim_replacements", "report_grants"):
        if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM " + table)).scalar():
            raise RuntimeError("已有业务记录，请保全数据后制定回退方案")
    op.drop_table("report_grants")
    op.drop_table("claim_replacements")
