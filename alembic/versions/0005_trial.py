"""试用账号授权，只新增表。"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table("trial_access",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("duty", sa.Text(), nullable=False),
        sa.Column("invite_digest", sa.Text(), unique=True),
        sa.Column("expires", sa.Integer(), nullable=False))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM trial_access")).scalar():
        raise RuntimeError("已有试用账号，请先保全数据并制定回退方案")
    op.drop_table("trial_access")
