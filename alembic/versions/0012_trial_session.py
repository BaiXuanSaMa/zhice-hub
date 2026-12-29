"""试用会话版本，用于停用和权限变更后的失效检查。"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.add_column("trial_access", sa.Column("session_version", sa.Integer(),
                  nullable=False, server_default=sa.text("0")))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM trial_access WHERE session_version > 0")).scalar():
        raise RuntimeError("已有账号变更记录，请先保全")
    with op.batch_alter_table("trial_access") as batch:
        batch.drop_column("session_version")
