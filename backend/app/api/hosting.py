"""Customer-facing shared-hosting site lifecycle.

Customers create PHP/static sites only. Document roots are derived from the
HostingAccount home directory; request-supplied host paths are never trusted.
"""
import os
import pwd
import re
import shutil

from flask import Blueprint, jsonify
from app import db
from app.api._request import json_object
from app.middleware.rbac import auth_required, get_current_user
from app.models import Application, Domain
from app.services.php_service import PHPService
from app.services.site_domain_service import SiteDomainService

hosting_bp = Blueprint("hosting", __name__)
_SITE_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")


def _customer_context():
    user = get_current_user()
    if user is None or not user.is_customer:
        return None, None, (jsonify({"error": "Customer hosting account required"}), 403)
    account = user.hosting_account
    if account is None or account.status != "active":
        return user, None, (jsonify({"error": "Hosting account is not active"}), 403)
    if not account.home_dir or not os.path.isabs(account.home_dir) or os.path.islink(account.home_dir):
        return user, None, (jsonify({"error": "Hosting home directory is unavailable"}), 403)
    home = os.path.realpath(account.home_dir)
    if not home.startswith(os.path.realpath("/home") + os.sep) or not os.path.isdir(home):
        return user, None, (jsonify({"error": "Hosting home directory is invalid"}), 403)
    return user, account, None


def _site_payload(app):
    domains = Domain.query_active().filter_by(application_id=app.id).all()
    first_domain = domains[0] if domains else None
    return {
        "id": app.id,
        "name": app.name,
        "type": app.app_type,
        "php_version": app.php_version,
        "status": app.status,
        "document_root": app.root_path,
        "domains": [row.to_dict() for row in domains],
        "url": SiteDomainService.site_url(
            first_domain.name,
            ssl=bool(first_domain.ssl_enabled),
        ) if first_domain else None,
        "created_at": app.created_at.isoformat() if app.created_at else None,
        "updated_at": app.updated_at.isoformat() if app.updated_at else None,
    }


def _installed_php_versions():
    try:
        versions = PHPService.get_installed_versions()
    except Exception:
        return []
    return [
        row for row in versions
        if row.get("fpm_installed") and row.get("fpm_running")
    ]


def _customer_sites_query(user):
    return (
        Application.query_active()
        .filter_by(user_id=user.id, managed_by="host")
        .filter(Application.app_type.in_(("php", "static")))
    )


@hosting_bp.route("/php-versions", methods=["GET"])
@auth_required()
def list_customer_php_versions():
    user, account, error = _customer_context()
    if error:
        return error
    return jsonify({
        "versions": [
            {"version": row["version"], "full_version": row.get("full_version")}
            for row in _installed_php_versions()
        ]
    }), 200


@hosting_bp.route("/sites", methods=["GET"])
@auth_required()
def list_customer_sites():
    user, account, error = _customer_context()
    if error:
        return error
    apps = _customer_sites_query(user).order_by(Application.created_at.desc()).all()
    return jsonify({"sites": [_site_payload(app) for app in apps]}), 200


@hosting_bp.route("/sites", methods=["POST"])
@auth_required()
def create_customer_site():
    user, account, error = _customer_context()
    if error:
        return error

    data = json_object()
    slug = (data.get("name") or "").strip().lower()
    if not _SITE_SLUG_RE.fullmatch(slug):
        return jsonify({
            "error": "Site name must be 1–32 lowercase letters, numbers, or hyphens and cannot start or end with a hyphen"
        }), 400

    app_type = (data.get("type") or "php").strip().lower()
    if app_type not in ("php", "static"):
        return jsonify({"error": "Only PHP and static websites are available in customer hosting"}), 400

    base_domain = SiteDomainService.base_domain()
    if not base_domain:
        return jsonify({
            "error": "The hosting administrator has not configured the managed-sites base domain yet"
        }), 409

    limit = int(account.max_websites or 0)
    existing_sites = _customer_sites_query(user).count()
    if limit and existing_sites >= limit:
        return jsonify({
            "error": f"Website limit reached ({existing_sites}/{limit})",
            "code": "hosting_limit_reached",
        }), 409

    php_version = None
    if app_type == "php":
        available = _installed_php_versions()
        choices = {row["version"] for row in available}
        requested = str(data.get("php_version") or "").strip()
        if not choices:
            return jsonify({"error": "No running PHP-FPM version is available on this server"}), 409
        if requested:
            if requested not in choices:
                return jsonify({"error": "The selected PHP-FPM version is not installed and running"}), 400
            php_version = requested
        else:
            php_version = max(choices, key=lambda value: tuple(int(part) for part in value.split(".")))

    service_name = f"{user.username[:20]}-{slug}"
    clash = Application.name_clash_error(service_name)
    if clash:
        return jsonify({"error": clash}), 409

    public_root = os.path.join(account.home_dir, "public_html")
    if os.path.islink(public_root) or not os.path.isdir(public_root):
        return jsonify({"error": "The hosting public_html directory is unavailable or unsafe"}), 409
    public_root = os.path.realpath(public_root)
    home = os.path.realpath(account.home_dir)
    if os.path.commonpath((home, public_root)) != home:
        return jsonify({"error": "The hosting public_html directory is outside the account home"}), 403

    document_root = os.path.join(public_root, slug)
    if os.path.lexists(document_root):
        return jsonify({"error": "A directory with this site name already exists"}), 409
    if os.path.commonpath((public_root, os.path.abspath(document_root))) != public_root:
        return jsonify({"error": "Invalid document root"}), 400

    dns_label = f"{user.username[:20]}-{slug}"
    if len(dns_label) > 63:
        dns_label = dns_label[:63].rstrip("-")

    try:
        os.makedirs(document_root, mode=0o755, exist_ok=False)
        account_info = pwd.getpwnam(account.unix_username)
        if app_type == "php":
            starter = "<?php\n// Your website is ready. Replace this file with your application.\n"
            filename = "index.php"
        else:
            starter = (
                "<!doctype html>\n<html lang=\"en\">\n<head>\n"
                "  <meta charset=\"utf-8\">\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
                f"  <title>{slug}</title>\n</head>\n<body>\n  <main><h1>{slug}</h1></main>\n</body>\n</html>\n"
            )
            filename = "index.html"
        starter_path = os.path.join(document_root, filename)
        with open(starter_path, "x", encoding="utf-8") as file:
            file.write(starter)
        os.chown(document_root, account_info.pw_uid, account_info.pw_gid)
        os.chown(starter_path, account_info.pw_uid, account_info.pw_gid)
        os.chmod(document_root, 0o755)
        os.chmod(starter_path, 0o644)

        app = Application(
            name=service_name,
            app_type=app_type,
            status="running",
            php_version=php_version,
            root_path=document_root,
            source="manual",
            managed_by="host",
            ingress_plane="nginx",
            environment_type="standalone",
            user_id=user.id,
            workspace_id=None,
        )
        db.session.add(app)
        db.session.flush()

        publication = SiteDomainService.give_subdomain(app, label=dns_label)
        if not publication.get("success"):
            raise RuntimeError(publication.get("error") or "Could not publish the website")

        db.session.refresh(app)
        return jsonify({
            "message": "Website created",
            "site": _site_payload(app),
            "publication": publication,
        }), 201
    except Exception as exc:
        db.session.rollback()
        try:
            if os.path.isdir(document_root) and os.path.commonpath((public_root, os.path.realpath(document_root))) == public_root:
                shutil.rmtree(document_root)
        except OSError:
            pass
        return jsonify({"error": str(exc)}), 400


@hosting_bp.route("/sites/<int:site_id>/publish", methods=["POST"])
@auth_required()
def republish_customer_site(site_id):
    user, account, error = _customer_context()
    if error:
        return error
    app = Application.query_active().filter_by(
        id=site_id,
        user_id=user.id,
        managed_by="host",
    ).first()
    if app is None or app.app_type not in ("php", "static"):
        return jsonify({"error": "Website not found"}), 404
    result = SiteDomainService.write_app_vhost(app)
    if result.get("warning"):
        return jsonify({"success": False, "warning": result["warning"], "nginx": result.get("nginx")}), 400
    return jsonify({"success": True, "nginx": result.get("nginx"), "site": _site_payload(app)}), 200
