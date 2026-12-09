from types import SimpleNamespace

import pytest

from app.exceptions import PermissionDeniedError
from app import customer_api_path_allowed
from app.models import HostingAccount
from app.services.file_service import FileService
from app.services.hosting_account_service import HostingAccountService
from app.api.hosting import _database_identifier
from app.services.nginx.rendering import render_site_config


def test_hosting_limits_default_to_unlimited():
    limits = HostingAccountService.validate_limits({})
    assert set(limits) == set(HostingAccount.LIMIT_FIELDS)
    assert all(value == 0 for value in limits.values())


def test_hosting_limits_accept_disk_and_inode_quotas():
    limits = HostingAccountService.validate_limits({
        "disk_quota_mb": 2048,
        "inode_quota": 100000,
    })
    assert limits["disk_quota_mb"] == 2048
    assert limits["inode_quota"] == 100000


def test_hosting_limits_accept_website_and_database_counts():
    limits = HostingAccountService.validate_limits({
        "max_websites": 3,
        "max_databases": 5,
        "max_database_users": 5,
    })
    assert limits["max_websites"] == 3
    assert limits["max_databases"] == 5
    assert limits["max_database_users"] == 5


@pytest.mark.parametrize("bad_limits", [
    {"cpu_limit_cores": 1},
    {"memory_limit_mb": 512},
    {"monthly_bandwidth_mb": 1000},
    {"made_up_limit": 1},
    {"disk_quota_mb": -1},
    {"inode_quota": True},
])
def test_unenforced_or_invalid_hosting_limits_are_rejected(bad_limits):
    with pytest.raises(ValueError):
        HostingAccountService.validate_limits(bad_limits)


@pytest.fixture
def customer_home(tmp_path, monkeypatch):
    home = tmp_path / "home" / "customer01"
    home.mkdir(parents=True)
    outside = tmp_path / "private"
    outside.mkdir()
    (home / "public_html").mkdir()
    (home / "public_html" / "index.html").write_text("hello", encoding="utf-8")
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (home / "escape").symlink_to(outside, target_is_directory=True)

    account = SimpleNamespace(
        home_dir=str(home),
        status="active",
        disk_quota_mb=2,
        inode_quota=100,
        quota_enforced=True,
    )
    monkeypatch.setattr(
        FileService,
        "customer_account_for_request",
        classmethod(lambda cls: account),
    )
    return home, outside, account


def test_customer_file_access_is_confined_to_own_home(customer_home):
    home, outside, _ = customer_home

    assert FileService.is_path_allowed(str(home))
    assert FileService.is_path_allowed(str(home / "public_html" / "index.html"))
    assert not FileService.is_path_allowed(str(outside))
    assert not FileService.is_path_allowed(str(home / "escape" / "secret.txt"))


def test_customer_can_upload_to_home_but_cannot_delete_home_root(customer_home):
    home, _, _ = customer_home

    # File upload validates the destination directory itself before joining a
    # filename, so the home root must be a valid destination.
    assert FileService.is_path_writable(str(home))
    assert FileService.is_path_writable(str(home / "public_html"))

    with pytest.raises(PermissionDeniedError, match="cannot be deleted"):
        FileService.delete(str(home))


def test_customer_disk_usage_reports_account_quota_not_host_mount(customer_home):
    home, _, account = customer_home
    (home / "public_html" / "small.txt").write_bytes(b"x" * 1024)

    usage = FileService.get_disk_usage(str(home))
    assert usage["total"] == 2 * 1024 * 1024
    assert usage["used"] >= 1024
    assert usage["inode_limit"] == 100
    assert usage["quota_enforced"] is True

    mounts = FileService.get_all_disk_mounts()
    assert len(mounts["mounts"]) == 1
    assert mounts["mounts"][0]["mountpoint"] == str(home)


@pytest.mark.parametrize("path", [
    "/api/v1/files/browse",
    "/api/v1/files/upload",
    "/api/v1/auth/me",
    "/api/v1/auth/logout",
    "/api/v1/hosting/sites",
    "/api/v1/hosting/sites/12/publish",
    "/api/v1/hosting/php-versions",
    "/api/v1/hosting/databases",
    "/api/v1/hosting/databases/12/credentials",
    "/api/v1/hosting/sites/12/domains",
    "/api/v1/hosting/sites/12/domains/7/ssl/enable",
])
def test_customer_api_allowlist_contains_only_customer_surfaces(path):
    assert customer_api_path_allowed(path)


@pytest.mark.parametrize("path", [
    "/api/v1/system/metrics",
    "/api/v1/system/capacity",
    "/api/v1/servers",
    "/api/v1/apps",
    "/api/v1/domains",
    "/api/v1/databases/mysql",
    "/api/v1/marketplace/registry",
    "/api/v1/files/s3/browse",
    "/api/v1/hosting-admin/sites",
])
def test_customer_api_allowlist_rejects_operator_surfaces(path):
    assert not customer_api_path_allowed(path)


def test_customer_database_login_identifiers_are_unique_and_mysql_safe():
    first = _database_identifier(14, 27, "main-production", username=True)
    second = _database_identifier(14, 27, "main-preview", username=True)
    assert first != second
    assert len(first) <= 32
    assert len(second) <= 32
    assert first.replace("_", "").isalnum()
    assert second.replace("_", "").isalnum()


def test_customer_database_names_fit_postgresql_identifier_limit():
    name = _database_identifier(123456, 789012, "a-very-long-database-name-for-a-customer-site")
    assert len(name) <= 63
    assert name.startswith("sk123456_789012_")


def test_customer_php_vhost_uses_valid_isolated_fpm_socket():
    result = render_site_config(
        name="c14-site",
        app_type="php",
        domains=["site.example.test"],
        root_path="/home/customer/public_html/site",
        php_version="8.2",
        upstream="unix:/run/php/php8.2-fpm-sk27.sock",
    )
    assert result["success"] is True
    assert "fastcgi_pass unix:/run/php/php8.2-fpm-sk27.sock;" in result["config"]


def test_customer_php_vhost_rejects_untrusted_socket_path():
    result = render_site_config(
        name="c14-site",
        app_type="php",
        domains=["site.example.test"],
        root_path="/home/customer/public_html/site",
        php_version="8.2",
        upstream="unix:/tmp/attacker.sock",
    )
    assert result["success"] is False
