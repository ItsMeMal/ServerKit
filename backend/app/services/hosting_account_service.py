"""Provision and enforce local shared-hosting customer accounts.

Linux user quotas enforce disk and inode limits when enabled on the home
filesystem. Website and database counts are enforced by the customer API.
Other cPanel/CloudLinux-style resource fields remain reserved and non-zero
values are rejected until their runtime enforcement is implemented.
"""

import os
import re
import shutil
import subprocess

try:
    import pwd
    import grp
except ImportError:
    pwd = None
    grp = None

from flask import current_app

from app import db
from app.models import HostingAccount

_USERNAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_SUPPORTED_LIMITS = {"disk_quota_mb", "inode_quota", "max_websites", "max_databases", "max_database_users"}


class HostingAccountService:
    """Linux account lifecycle and hosting-limit validation."""

    @staticmethod
    def validate_limits(limits):
        if limits is None:
            limits = {}
        if not isinstance(limits, dict):
            raise ValueError("hosting_limits must be an object")

        unknown = set(limits) - set(HostingAccount.LIMIT_FIELDS)
        if unknown:
            raise ValueError(f"Unknown hosting limits: {', '.join(sorted(unknown))}")

        normalized = {field: 0 for field in HostingAccount.LIMIT_FIELDS}
        for field, value in limits.items():
            if isinstance(value, bool):
                raise ValueError(f"{field} must be a non-negative number")
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{field} must be a non-negative integer")
            if isinstance(value, float) and not value.is_integer():
                raise ValueError(f"{field} must be a non-negative integer")
            if isinstance(value, str) and value.strip() != str(number):
                raise ValueError(f"{field} must be a non-negative integer")
            if number < 0:
                raise ValueError(f"{field} cannot be negative")
            normalized[field] = number

        unsupported = [
            field for field, value in normalized.items()
            if value > 0 and field not in _SUPPORTED_LIMITS
        ]
        if unsupported:
            raise ValueError(
                "These limits are not enforced yet and cannot be assigned: "
                + ", ".join(unsupported)
            )
        return normalized

    @staticmethod
    def _run(command, *, timeout=30):
        try:
            return subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"Required system command is unavailable: {command[0]}") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "").strip()
            raise RuntimeError(detail or f"{command[0]} failed") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{command[0]} timed out") from exc

    @classmethod
    def remove_linux_user(cls, username):
        """Remove a just-provisioned hosting user and its home after DB rollback."""
        if not isinstance(username, str) or not _USERNAME_RE.fullmatch(username):
            raise ValueError("Invalid hosting username")
        if pwd is not None:
            try:
                pwd.getpwnam(username)
            except KeyError:
                return False
        userdel = shutil.which("userdel")
        if not userdel:
            raise RuntimeError("userdel is required to clean up a failed hosting provision")
        cls._run([userdel, "--remove", username])
        return True

    @staticmethod
    def _home_root():
        root = current_app.config.get("HOSTING_HOME_ROOT", "/home")
        root = os.path.abspath(root)
        if root != "/home" and not current_app.config.get("TESTING"):
            raise RuntimeError("HOSTING_HOME_ROOT is restricted to /home on production hosts")
        return root

    @classmethod
    def _filesystem_for(cls, home_dir):
        findmnt = shutil.which("findmnt")
        if not findmnt:
            raise RuntimeError("findmnt is required to apply per-user filesystem quotas")
        result = cls._run([findmnt, "-n", "-o", "TARGET", "-T", home_dir])
        mountpoint = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
        if not mountpoint or not os.path.isabs(mountpoint):
            raise RuntimeError("Could not determine the filesystem hosting the customer home")
        return mountpoint

    @classmethod
    def _apply_user_quota(cls, username, home_dir, limits):
        disk_mb = limits["disk_quota_mb"]
        inodes = limits["inode_quota"]
        if not disk_mb and not inodes:
            return False

        setquota = shutil.which("setquota")
        if not setquota:
            raise RuntimeError("quota tools are required to enforce disk and inode limits")

        mountpoint = cls._filesystem_for(home_dir)
        blocks = f"{disk_mb}M" if disk_mb else "0"
        inode_limit = str(inodes) if inodes else "0"
        # Soft and hard limits are equal: no grace-period overage is advertised.
        cls._run([
            setquota, "-u", username,
            blocks, blocks,
            inode_limit, inode_limit,
            mountpoint,
        ])
        return True

    @classmethod
    def create_for_user(cls, user, limits):
        """Create a dedicated Linux account and its hosting home directory.

        The API process must run as root. If quota enforcement is requested,
        the target filesystem must already have user quotas enabled; otherwise
        provisioning fails rather than silently creating an unlimited account.
        """
        normalized = cls.validate_limits(limits)
        username = (user.username or "").strip().lower()
        if not _USERNAME_RE.fullmatch(username):
            raise ValueError(
                "Customer username must be 3–32 lowercase characters, "
                "start with a letter, and contain only letters, digits, or underscores"
            )
        if username in {
            "root", "daemon", "bin", "sys", "sync", "games", "man", "lp",
            "mail", "news", "uucp", "proxy", "www-data", "nginx", "mysql",
            "postgres", "nobody", "ftp", "systemd-network",
        }:
            raise ValueError("This username is reserved by the operating system")

        if os.name != "posix" or not hasattr(os, "geteuid") or pwd is None or grp is None:
            raise RuntimeError("Customer hosting accounts can only be provisioned on Linux")
        if os.geteuid() != 0:
            raise RuntimeError("ServerKit must run with root privileges to provision hosting users")

        try:
            pwd.getpwnam(username)
        except KeyError:
            pass
        else:
            raise ValueError("A Linux account with this username already exists")

        home_root = cls._home_root()
        os.makedirs(home_root, mode=0o755, exist_ok=True)
        home_dir = os.path.join(home_root, username)
        if os.path.commonpath((home_root, os.path.abspath(home_dir))) != home_root:
            raise ValueError("Invalid customer home path")
        if os.path.lexists(home_dir):
            raise ValueError("The customer home directory already exists")

        useradd = shutil.which("useradd")
        if not useradd:
            raise RuntimeError("useradd is required to provision hosting accounts")
        nologin = next(
            (candidate for candidate in ("/usr/sbin/nologin", "/sbin/nologin")
             if os.path.exists(candidate)),
            "/bin/false",
        )

        if grp is None:
            raise RuntimeError("POSIX group lookup is required for shared-hosting isolation")
        try:
            web_group = grp.getgrnam("www-data")
        except KeyError as exc:
            raise RuntimeError(
                "The www-data group is required for isolated PHP-FPM and Nginx access"
            ) from exc

        created_os_user = False
        try:
            cls._run([
                useradd, "--create-home", "--home-dir", home_dir,
                "--shell", nologin, "--user-group", username,
            ])
            created_os_user = True
            account_info = pwd.getpwnam(username)

            for directory in ("public_html", "logs", "tmp", "mail", "backups"):
                path = os.path.join(home_dir, directory)
                os.makedirs(path, mode=0o700, exist_ok=False)
                if directory == "public_html":
                    # Nginx needs traversal/read access, but PHP workers from
                    # other customer UIDs must not be able to enter this home.
                    os.chown(path, account_info.pw_uid, web_group.gr_gid)
                    os.chmod(path, 0o750)
                else:
                    os.chown(path, account_info.pw_uid, account_info.pw_gid)
                    os.chmod(path, 0o700)

            # Owner = customer; group execute = web server; no access for
            # other customer UIDs. FPM pools run as the owning customer UID.
            os.chown(home_dir, account_info.pw_uid, web_group.gr_gid)
            os.chmod(home_dir, 0o710)

            quota_enforced = cls._apply_user_quota(username, home_dir, normalized)
            hosting_account = HostingAccount(
                user_id=user.id,
                unix_username=username,
                home_dir=home_dir,
                status="active",
                quota_enforced=quota_enforced,
                **normalized,
            )
            db.session.add(hosting_account)
            return hosting_account
        except Exception:
            if created_os_user:
                try:
                    cls.remove_linux_user(username)
                except RuntimeError:
                    current_app.logger.exception(
                        "Failed to clean up Linux user after failed hosting provisioning"
                    )
            raise

    @classmethod
    def update_limits(cls, hosting_account, limits):
        """Update supported limits before persisting the change."""
        normalized = cls.validate_limits(limits)
        was_limited = bool(hosting_account.disk_quota_mb or hosting_account.inode_quota)
        will_be_limited = bool(normalized["disk_quota_mb"] or normalized["inode_quota"])

        # Apply quota even when clearing the last configured limit.
        if was_limited or will_be_limited:
            quota_values = {
                "disk_quota_mb": normalized["disk_quota_mb"],
                "inode_quota": normalized["inode_quota"],
            }
            hosting_account.quota_enforced = cls._apply_user_quota(
                hosting_account.unix_username,
                hosting_account.home_dir,
                quota_values,
            )
        for field, value in normalized.items():
            setattr(hosting_account, field, value)
        return hosting_account
