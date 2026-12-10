"""Per-customer shared-hosting account and enforced resource limits."""

from datetime import datetime

from app import db


class HostingAccount(db.Model):
    """A customer-owned Unix account managed by the hosting control plane.

    Zero-valued limits mean unlimited. Disk and inode limits are enforced by
    Linux user quotas; other limits are persisted here until their respective
    runtime enforcers are enabled.
    """

    __tablename__ = "hosting_accounts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    unix_username = db.Column(db.String(32), nullable=False, unique=True, index=True)
    home_dir = db.Column(db.String(512), nullable=False, unique=True)
    status = db.Column(db.String(24), nullable=False, default="active", index=True)

    # Filesystem quotas. These are hard limits applied with setquota.
    disk_quota_mb = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    inode_quota = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")

    # Account-level limits for the remaining hosting surfaces.
    monthly_bandwidth_mb = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")
    cpu_limit_cores = db.Column(db.Float, nullable=False, default=0, server_default="0")
    memory_limit_mb = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    io_limit_mbps = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    iops_limit = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_processes = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_entry_processes = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_websites = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_addon_domains = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_subdomains = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_aliases = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_databases = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_database_users = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_ftp_accounts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_email_accounts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    max_email_quota_mb = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")
    max_cron_jobs = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    quota_backend = db.Column(db.String(32), nullable=False, default="linux-user-quota")
    quota_enforced = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user = db.relationship("User", back_populates="hosting_account")

    LIMIT_FIELDS = (
        "disk_quota_mb",
        "inode_quota",
        "monthly_bandwidth_mb",
        "cpu_limit_cores",
        "memory_limit_mb",
        "io_limit_mbps",
        "iops_limit",
        "max_processes",
        "max_entry_processes",
        "max_websites",
        "max_addon_domains",
        "max_subdomains",
        "max_aliases",
        "max_databases",
        "max_database_users",
        "max_ftp_accounts",
        "max_email_accounts",
        "max_email_quota_mb",
        "max_cron_jobs",
    )

    def limits_dict(self):
        return {field: getattr(self, field) for field in self.LIMIT_FIELDS}

    def to_dict(self, include_home=False):
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "username": self.unix_username,
            "status": self.status,
            "limits": self.limits_dict(),
            "quota_backend": self.quota_backend,
            "quota_enforced": bool(self.quota_enforced),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_home:
            data["home_dir"] = self.home_dir
        return data
