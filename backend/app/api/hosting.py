"""Customer-facing shared-hosting site lifecycle.

Customers create PHP/static sites only. Document roots are derived from the
HostingAccount home directory; request-supplied host paths are never trusted.
"""
import hashlib
import os
import re
import shutil
import secrets
import string

try:
    import pwd
    import grp
except ImportError:
    pwd = None
    grp = None

from flask import Blueprint, current_app, jsonify
from app import db
from app.api._request import json_object
from app.middleware.rbac import auth_required, get_current_user
from app.models import Application, Domain, ManagedDatabase
from app.services.audit_service import AuditService
from app.services.database_service import DatabaseService
from app.services.managed_database_service import ManagedDatabaseService
from app.services.php_service import PHPService
from app.services.site_domain_service import SiteDomainService
from app.services.ssl_service import SSLService, get_acme_contact, remember_acme_contact
from app.services.nginx_service import NginxService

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
    domains = (
        Domain.query_active()
        .filter_by(application_id=app.id)
        .order_by(Domain.is_primary.desc(), Domain.id.asc())
        .all()
    )
    domain_payloads = []
    for row in domains:
        base = SiteDomainService.covering_base(row.name)
        wildcard_ssl = bool(base and SiteDomainService.https_enabled(base))
        item = row.to_dict()
        item["wildcard_ssl"] = wildcard_ssl
        item["effective_ssl"] = bool(row.ssl_enabled or wildcard_ssl)
        domain_payloads.append(item)

    first_domain = domains[0] if domains else None
    first_payload = domain_payloads[0] if domain_payloads else None
    return {
        "id": app.id,
        "name": app.name,
        "type": app.app_type,
        "php_version": app.php_version,
        "status": app.status,
        "document_root": app.root_path,
        "domains": domain_payloads,
        "url": SiteDomainService.site_url(
            first_domain.name,
            ssl=bool(first_payload["effective_ssl"]),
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
        .filter_by(user_id=user.id, source="manual")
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

    service_name = f"c{user.id}-{slug}"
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

    fpm_pool_name = None
    fpm_pool_created = False
    try:
        os.makedirs(document_root, mode=0o755, exist_ok=False)
        if pwd is None or not hasattr(os, 'chown'):
            raise RuntimeError('Customer website provisioning requires a Linux host')
        account_info = pwd.getpwnam(account.unix_username)
        if grp is None:
            raise RuntimeError("POSIX group lookup is required for website publishing")
        web_gid = grp.getgrnam("www-data").gr_gid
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
        # Nginx reads the site's public tree through www-data; customer PHP
        # workers still own it by UID and cannot traverse another home directory.
        os.chown(document_root, account_info.pw_uid, web_gid)
        os.chown(starter_path, account_info.pw_uid, web_gid)
        os.chmod(document_root, 0o750)
        os.chmod(starter_path, 0o640)

        app = Application(
            name=service_name,
            app_type=app_type,
            status="running",
            php_version=php_version,
            root_path=document_root,
            source="manual",
            # NULL means this is a ServerKit-managed site. 'host' is reserved
            # for adopted sites whose existing nginx configuration belongs to
            # an external operator and must never be rewritten by the panel.
            managed_by=None,
            ingress_plane="nginx",
            environment_type="standalone",
            user_id=user.id,
            workspace_id=None,
        )
        db.session.add(app)
        db.session.flush()

        if app_type == "php":
            fpm_pool_name = f"sk{app.id}"
            pool_result = PHPService.create_pool(
                php_version,
                fpm_pool_name,
                config={
                    "user": account.unix_username,
                    "group": account.unix_username,
                    "open_basedir": f"{account.home_dir}:/tmp:/usr/share/php",
                    "max_children": 5,
                    "start_servers": 1,
                    "min_spare": 1,
                    "max_spare": 2,
                },
            )
            if not pool_result.get("success"):
                raise RuntimeError(pool_result.get("error") or "Could not create the isolated PHP-FPM pool")
            fpm_pool_created = True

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
        if fpm_pool_created and fpm_pool_name:
            PHPService.delete_pool(php_version, fpm_pool_name)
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


def _validate_customer_domain_name(raw_name):
    from app.api.domains import validate_and_sanitize_domain
    name, error = validate_and_sanitize_domain(raw_name)
    if error:
        return name, error

    reserved_suffixes = (
        ".localhost", ".local", ".internal", ".test", ".invalid",
        ".example", ".lan", ".home.arpa",
    )
    if name == "localhost" or name.endswith(reserved_suffixes):
        return None, "Local and reserved hostnames cannot be added as custom domains"

    for base in SiteDomainService.all_base_domains():
        base = (base or "").strip().lower().rstrip(".")
        if base and (name == base or name.endswith("." + base)):
            return None, "This hostname belongs to the hosting administrator's managed-sites domain"

    panel_host = (SiteDomainService.panel_host() or "").strip().lower().rstrip(".")
    if panel_host and (name == panel_host or name.endswith("." + panel_host)):
        return None, "The ServerKit panel hostname cannot be assigned to a customer website"

    return name, None


def _owned_customer_domain(app, domain_id):
    return Domain.query_active().filter_by(
        id=domain_id,
        application_id=app.id,
    ).first()


@hosting_bp.route("/sites/<int:site_id>/domains", methods=["POST"])
@auth_required()
def add_customer_domain(site_id):
    user, account, error = _customer_context()
    if error:
        return error
    app = _owned_hosting_app(user, site_id)
    if app is None:
        return jsonify({"error": "Website not found"}), 404

    data = json_object()
    name, validation_error = _validate_customer_domain_name(data.get("name"))
    if validation_error:
        return jsonify({"error": validation_error}), 400
    if Domain.query_active().filter_by(name=name).first():
        return jsonify({"error": "This domain is already attached to a website"}), 409

    is_primary = not bool(Domain.query_active().filter_by(application_id=app.id).first())
    domain = Domain(
        name=name,
        is_primary=is_primary,
        application_id=app.id,
        ssl_enabled=False,
        ssl_auto_renew=True,
    )
    db.session.add(domain)
    db.session.commit()

    published = SiteDomainService.write_app_vhost(app)
    warning = published.get("warning")
    AuditService.log(
        action="hosting.domain.create",
        user_id=user.id,
        target_type="domain",
        target_id=domain.id,
        details={"domain": name, "site_id": app.id},
    )
    db.session.commit()

    try:
        server_ip = SiteDomainService.server_ip()
    except Exception:
        server_ip = None
    return jsonify({
        "message": "Domain added",
        "domain": domain.to_dict(),
        "nginx": published.get("nginx"),
        "warning": warning,
        "dns_record": {"type": "A", "name": name, "value": server_ip} if server_ip else None,
    }), 201


@hosting_bp.route("/sites/<int:site_id>/domains/<int:domain_id>", methods=["DELETE"])
@auth_required()
def delete_customer_domain(site_id, domain_id):
    user, account, error = _customer_context()
    if error:
        return error
    app = _owned_hosting_app(user, site_id)
    if app is None:
        return jsonify({"error": "Website not found"}), 404
    domain = _owned_customer_domain(app, domain_id)
    if domain is None:
        return jsonify({"error": "Domain not found"}), 404
    if domain.is_primary:
        return jsonify({"error": "The primary managed subdomain is reserved for this website and cannot be removed"}), 409

    name = domain.name
    domain.soft_delete(user_id=user.id)
    db.session.commit()
    remaining = Domain.query_active().filter_by(application_id=app.id).count()
    if remaining:
        published = SiteDomainService.write_app_vhost(app)
    else:
        NginxService.disable_site(app.name)
        published = {"nginx": NginxService.delete_site(app.name), "warning": None}

    AuditService.log(
        action="hosting.domain.delete",
        user_id=user.id,
        target_type="domain",
        target_id=domain_id,
        details={"domain": name, "site_id": app.id},
    )
    db.session.commit()
    return jsonify({
        "success": True,
        "warning": published.get("warning"),
        "nginx": published.get("nginx"),
    }), 200


@hosting_bp.route("/sites/<int:site_id>/domains/<int:domain_id>/ssl/enable", methods=["POST"])
@auth_required()
def enable_customer_domain_ssl(site_id, domain_id):
    user, account, error = _customer_context()
    if error:
        return error
    app = _owned_hosting_app(user, site_id)
    if app is None:
        return jsonify({"error": "Website not found"}), 404
    domain = _owned_customer_domain(app, domain_id)
    if domain is None:
        return jsonify({"error": "Domain not found"}), 404

    base = SiteDomainService.covering_base(domain.name)
    if base and SiteDomainService.https_enabled(base):
        return jsonify({
            "message": "SSL is already covered by the managed wildcard certificate",
            "domain": domain.to_dict(),
        }), 200

    data = json_object()
    email = get_acme_contact(data.get("email"))
    if not email:
        return jsonify({"error": "An email address is required for Let's Encrypt. Set a default ACME contact in panel settings or provide one here."}), 400

    result = SSLService.obtain_certificate(domains=[domain.name], email=email, use_nginx=True)
    if not result.get("success"):
        return jsonify({"error": result.get("error") or "Could not issue the certificate"}), 400

    ssl_error = SiteDomainService.enable_domain_ssl(
        app, domain, result["certificate_path"], result["private_key_path"]
    )
    if ssl_error:
        return jsonify({"error": ssl_error}), 400
    remember_acme_contact(data.get("email"), user_id=user.id)
    AuditService.log(
        action="hosting.domain.ssl.enable",
        user_id=user.id,
        target_type="domain",
        target_id=domain.id,
        details={"domain": domain.name},
    )
    db.session.commit()
    return jsonify({
        "message": "SSL enabled",
        "domain": domain.to_dict(),
    }), 200


@hosting_bp.route("/sites/<int:site_id>/domains/<int:domain_id>/ssl/disable", methods=["POST"])
@auth_required()
def disable_customer_domain_ssl(site_id, domain_id):
    user, account, error = _customer_context()
    if error:
        return error
    app = _owned_hosting_app(user, site_id)
    if app is None:
        return jsonify({"error": "Website not found"}), 404
    domain = _owned_customer_domain(app, domain_id)
    if domain is None:
        return jsonify({"error": "Domain not found"}), 404

    domain.ssl_enabled = False
    db.session.commit()
    published = SiteDomainService.write_app_vhost(app)
    AuditService.log(
        action="hosting.domain.ssl.disable",
        user_id=user.id,
        target_type="domain",
        target_id=domain.id,
        details={"domain": domain.name},
    )
    db.session.commit()
    return jsonify({
        "message": "SSL disabled",
        "warning": published.get("warning"),
        "domain": domain.to_dict(),
    }), 200


def _owned_hosting_app(user, site_id):
    return Application.query_active().filter_by(
        id=site_id,
        user_id=user.id,
        source="manual",
    ).filter(Application.app_type.in_(("php", "static"))).first()


def _database_identifier(user_id, site_id, slug, *, username=False):
    clean_slug = re.sub(r"[^a-z0-9_]", "_", slug.lower()).strip("_") or "db"
    if username:
        # MySQL usernames are limited to 32 characters. A digest prevents two
        # database labels sharing an 8-character prefix from reusing a login.
        digest = hashlib.sha256(slug.lower().encode("utf-8")).hexdigest()[:8]
        return f"sk{user_id % 1000000:06d}_{site_id % 1000000:06d}_{digest}"[:32]
    return f"sk{user_id}_{site_id}_{clean_slug[:24]}"[:63]


def _owned_managed_databases(user):
    app_ids = [
        row[0] for row in _customer_sites_query(user)
        .with_entities(Application.id)
        .all()
    ]
    if not app_ids:
        return []
    return (
        ManagedDatabase.query_active()
        .filter(ManagedDatabase.owner_application_id.in_(app_ids))
        .filter(ManagedDatabase.engine.in_(("mysql", "postgresql")))
        .order_by(ManagedDatabase.created_at.desc())
        .all()
    )


@hosting_bp.route("/databases", methods=["GET"])
@auth_required()
def list_customer_databases():
    user, account, error = _customer_context()
    if error:
        return error
    apps = {
        app.id: app.name
        for app in _customer_sites_query(user).all()
    }
    rows = _owned_managed_databases(user)
    return jsonify({
        "databases": [
            {
                "id": row.id,
                "engine": row.engine,
                "name": row.name,
                "username": row.admin_username,
                "host": row.host,
                "site_id": row.owner_application_id,
                "site_name": apps.get(row.owner_application_id),
                "has_password": bool(row.admin_secret_encrypted),
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }), 200


@hosting_bp.route("/databases", methods=["POST"])
@auth_required()
def create_customer_database():
    user, account, error = _customer_context()
    if error:
        return error
    data = json_object()
    site_id = data.get("site_id")
    slug = (data.get("name") or "").strip().lower()
    engine = (data.get("engine") or "mysql").strip().lower()

    if not isinstance(site_id, int):
        return jsonify({"error": "site_id is required"}), 400
    if not _SITE_SLUG_RE.fullmatch(slug):
        return jsonify({"error": "Database name must be 1–32 lowercase letters, numbers, or hyphens"}), 400
    if engine not in ("mysql", "postgresql"):
        return jsonify({"error": "Only MySQL and PostgreSQL databases are supported"}), 400

    app = _owned_hosting_app(user, site_id)
    if app is None:
        return jsonify({"error": "Website not found"}), 404

    current = _owned_managed_databases(user)
    db_limit = int(account.max_databases or 0)
    user_limit = int(account.max_database_users or 0)
    if db_limit and len(current) >= db_limit:
        return jsonify({
            "error": f"Database limit reached ({len(current)}/{db_limit})",
            "code": "hosting_limit_reached",
        }), 409
    if user_limit and len(current) >= user_limit:
        return jsonify({
            "error": f"Database-user limit reached ({len(current)}/{user_limit})",
            "code": "hosting_limit_reached",
        }), 409

    db_name = _database_identifier(user.id, app.id, slug)
    db_user = _database_identifier(user.id, app.id, slug, username=True)
    password = ''.join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*") for _ in range(24))

    # A tracked tombstone may still hold the table's unique key, and an
    # untracked server database must never be silently adopted by a customer.
    if ManagedDatabase.query.filter_by(engine=engine, host="localhost", name=db_name).first():
        return jsonify({"error": "A database with this generated name already exists or is reserved"}), 409
    existing_names = (
        DatabaseService.mysql_list_databases()
        if engine == "mysql"
        else DatabaseService.pg_list_databases()
    )
    if any(row.get("name") == db_name for row in existing_names):
        return jsonify({"error": "A database with this generated name already exists on the server"}), 409

    existing_users = (
        DatabaseService.mysql_list_users()
        if engine == "mysql"
        else DatabaseService.pg_list_users()
    )
    if any(
        row.get("user") == db_user
        and (engine != "mysql" or row.get("host", "localhost") == "localhost")
        for row in existing_users
    ):
        return jsonify({"error": "The generated database login already exists or is reserved"}), 409

    created_user = False
    created_database = False
    try:
        if engine == "mysql":
            database_result = DatabaseService.mysql_create_database(db_name)
            if not database_result.get("success"):
                return jsonify({"error": database_result.get("error") or "Could not create MySQL database"}), 400
            created_database = True
            user_result = DatabaseService.mysql_create_user(db_user, password, "localhost")
            if not user_result.get("success"):
                raise RuntimeError(user_result.get("error") or "Could not create MySQL user")
            created_user = True
            grant_result = DatabaseService.mysql_grant_privileges(db_user, db_name, "ALL", "localhost")
            if not grant_result.get("success"):
                raise RuntimeError(grant_result.get("error") or "Could not grant database privileges")
        else:
            user_result = DatabaseService.pg_create_user(db_user, password)
            if not user_result.get("success"):
                raise RuntimeError(user_result.get("error") or "Could not create PostgreSQL user")
            created_user = True
            database_result = DatabaseService.pg_create_database(db_name, owner=db_user)
            if not database_result.get("success"):
                raise RuntimeError(database_result.get("error") or "Could not create PostgreSQL database")
            created_database = True

        managed = ManagedDatabaseService.record_provisioned(
            engine,
            db_name,
            admin_username=db_user,
            admin_secret=password,
            owner_application_id=app.id,
            workspace_id=app.workspace_id,
        )
        AuditService.log(
            action="hosting.database.create",
            user_id=user.id,
            target_type="managed_database",
            target_id=managed.id,
            details={"engine": engine, "name": db_name, "site_id": app.id},
        )
        db.session.commit()
        return jsonify({
            "message": "Database created",
            "database": {
                "id": managed.id,
                "engine": managed.engine,
                "name": managed.name,
                "username": db_user,
                "host": managed.host,
                "site_id": app.id,
                "site_name": app.name,
            },
            "credentials": {
                "host": managed.host,
                "port": managed.effective_port(),
                "database": db_name,
                "username": db_user,
                "password": password,
            },
        }), 201
    except Exception as exc:
        db.session.rollback()
        if engine == "mysql":
            if created_user:
                DatabaseService.mysql_drop_user(db_user, "localhost")
            if created_database:
                DatabaseService.mysql_drop_database(db_name)
        else:
            if created_database:
                DatabaseService.pg_drop_database(db_name)
            if created_user:
                DatabaseService.pg_drop_user(db_user)
        current_app.logger.exception("Customer database provisioning failed")
        return jsonify({"error": str(exc)}), 400


@hosting_bp.route("/databases/<int:database_id>/credentials", methods=["POST"])
@auth_required()
def reveal_customer_database_credentials(database_id):
    user, account, error = _customer_context()
    if error:
        return error
    app_ids = [row[0] for row in _customer_sites_query(user).with_entities(Application.id).all()]
    managed = ManagedDatabase.query_active().filter_by(id=database_id).first()
    if managed is None or managed.owner_application_id not in app_ids:
        return jsonify({"error": "Database not found"}), 404
    password = managed.admin_secret
    AuditService.log(
        action="hosting.database.credentials_revealed",
        user_id=user.id,
        target_type="managed_database",
        target_id=managed.id,
        details={"engine": managed.engine, "name": managed.name},
    )
    db.session.commit()
    return jsonify({
        "host": managed.host,
        "port": managed.effective_port(),
        "database": managed.name,
        "username": managed.admin_username,
        "password": password,
    }), 200


@hosting_bp.route("/databases/<int:database_id>", methods=["DELETE"])
@auth_required()
def delete_customer_database(database_id):
    user, account, error = _customer_context()
    if error:
        return error
    app_ids = [row[0] for row in _customer_sites_query(user).with_entities(Application.id).all()]
    managed = ManagedDatabase.query_active().filter_by(id=database_id).first()
    if managed is None or managed.owner_application_id not in app_ids:
        return jsonify({"error": "Database not found"}), 404

    if managed.engine == "mysql":
        dropped = DatabaseService.mysql_drop_database(managed.name)
        if not dropped.get("success"):
            return jsonify({"error": dropped.get("error") or "Could not drop database"}), 400
        user_dropped = DatabaseService.mysql_drop_user(managed.admin_username, "localhost")
        if not user_dropped.get("success"):
            return jsonify({"error": user_dropped.get("error") or "Database was dropped but its login could not be removed. Retry deletion."}), 400
    elif managed.engine == "postgresql":
        dropped = DatabaseService.pg_drop_database(managed.name)
        if not dropped.get("success"):
            return jsonify({"error": dropped.get("error") or "Could not drop database"}), 400
        user_dropped = DatabaseService.pg_drop_user(managed.admin_username)
        if not user_dropped.get("success"):
            return jsonify({"error": user_dropped.get("error") or "Database was dropped but its login could not be removed. Retry deletion."}), 400

    engine = managed.engine
    database_name = managed.name
    ManagedDatabaseService._delete_managed_policy(managed)
    db.session.delete(managed)
    AuditService.log(
        action="hosting.database.delete",
        user_id=user.id,
        target_type="managed_database",
        target_id=database_id,
        details={"engine": engine, "name": database_name},
    )
    db.session.commit()
    return jsonify({"success": True}), 200
