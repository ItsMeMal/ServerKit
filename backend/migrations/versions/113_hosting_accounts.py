"""Create hosting accounts for customer-mode users."""

import sqlalchemy as sa
from alembic import op

revision = "113_hosting_accounts"
down_revision = "112_agent_permission_levels"
branch_labels = None
depends_on = None


def upgrade():
    # MigrationService performs db.create_all() before Alembic on existing
    # installations. That may create this model table before this revision is
    # reached, so make this revision safe to resume in that state.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "hosting_accounts" in inspector.get_table_names():
        existing_indexes = {
            index["name"] for index in inspector.get_indexes("hosting_accounts")
        }
        expected_indexes = (
            ("ix_hosting_accounts_user_id", ["user_id"], True),
            ("ix_hosting_accounts_unix_username", ["unix_username"], True),
            ("ix_hosting_accounts_status", ["status"], False),
        )
        for name, columns, unique in expected_indexes:
            if name not in existing_indexes:
                op.create_index(name, "hosting_accounts", columns, unique=unique)
        return

    op.create_table(
        "hosting_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("unix_username", sa.String(32), nullable=False),
        sa.Column("home_dir", sa.String(512), nullable=False, unique=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("disk_quota_mb", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("inode_quota", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("monthly_bandwidth_mb", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cpu_limit_cores", sa.Float(), nullable=False, server_default="0"),
        sa.Column("memory_limit_mb", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("io_limit_mbps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("iops_limit", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_processes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_entry_processes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_websites", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_addon_domains", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_subdomains", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_aliases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_databases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_database_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_ftp_accounts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_email_accounts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_email_quota_mb", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_cron_jobs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quota_backend", sa.String(32), nullable=False, server_default="linux-user-quota"),
        sa.Column("quota_enforced", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_hosting_accounts_user_id", "hosting_accounts", ["user_id"], unique=True)
    op.create_index("ix_hosting_accounts_unix_username", "hosting_accounts", ["unix_username"], unique=True)
    op.create_index("ix_hosting_accounts_status", "hosting_accounts", ["status"])


def downgrade():
    op.drop_index("ix_hosting_accounts_status", table_name="hosting_accounts")
    op.drop_index("ix_hosting_accounts_unix_username", table_name="hosting_accounts")
    op.drop_index("ix_hosting_accounts_user_id", table_name="hosting_accounts")
    op.drop_table("hosting_accounts")
