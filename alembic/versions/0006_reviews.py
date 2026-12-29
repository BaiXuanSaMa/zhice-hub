"""教师成果确认与学院审核。"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"


def upgrade():
    op.create_table("workload_reviews",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("guidance_projects.id"), primary_key=True),
        sa.Column("occurred", sa.Text(), nullable=False),
        sa.Column("college", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("confirmed", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("approved_key", sa.Text(), unique=True),
        sa.Column("quota_slot", sa.Text(), unique=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM workload_reviews")).scalar():
        raise RuntimeError("已有成果审核记录，请保全数据后制定回退方案")
    op.drop_table("workload_reviews")
