"""Vercel-compatible BlueLedger web application."""

import base64
import binascii
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from flask import Flask, jsonify, redirect, request, send_file, send_from_directory

from course_history import read_course_history
from dashboard import dashboard_data
from student_tools import student_area
from studentvue import AuthenticationError, StudentVue, VueError, load_config, validate_origin
from web_sessions import MemoryStore, RedisStore, Sessions, StoreError

ROOT = Path(__file__).resolve().parent
ASSETS = {"dashboard.js": "text/javascript", "login.js": "text/javascript",
          "dashboard.css": "text/css"}


def application_settings():
    production = os.environ.get("VERCEL") == "1" or os.environ.get("APP_ENV") == "production"
    port = os.environ.get("BLUELEDGER_WEB_PORT", "8767")
    district = os.environ.get("STUDENTVUE_URL", "")
    if not district and not production:
        district = load_config()["STUDENTVUE_URL"]
    return {
        "PRODUCTION": production,
        "APP_ORIGIN": os.environ.get("APP_ORIGIN", "" if production else f"http://127.0.0.1:{port}"),
        "DISTRICT": district,
        "SESSION_KEY": os.environ.get("BLUELEDGER_SESSION_KEY", ""),
        "REDIS_URL": os.environ.get("UPSTASH_REDIS_REST_URL", ""),
        "REDIS_TOKEN": os.environ.get("UPSTASH_REDIS_REST_TOKEN", ""),
    }


def create_app(config=None, store=None, client_factory=StudentVue):
    app = Flask(__name__, static_folder=None)
    app.config.update(application_settings())
    if config:
        app.config.update(config)
    app.config["MAX_CONTENT_LENGTH"] = 8192
    production = app.config["PRODUCTION"]
    cookie_name = "__Host-blueledger_session" if production else "blueledger_session"
    sessions = None
    origin = app.config["APP_ORIGIN"].rstrip("/")
    try:
        parts = urlsplit(origin)
        if (not parts.hostname or parts.username or parts.password or parts.path or parts.query
                or parts.fragment or parts.scheme not in (("https",) if production else ("http", "https"))
                or (not production and parts.hostname not in ("localhost", "127.0.0.1"))):
            raise ValueError()
        district = validate_origin(app.config["DISTRICT"])
        key = app.config["SESSION_KEY"]
        if production and (not key or (store is None and not (
                app.config["REDIS_URL"] and app.config["REDIS_TOKEN"]))):
            raise ValueError()
        if store is None:
            if app.config["REDIS_URL"] and app.config["REDIS_TOKEN"]:
                store = RedisStore(app.config["REDIS_URL"], app.config["REDIS_TOKEN"])
            elif not production:
                store = MemoryStore()
            else:
                raise ValueError()
        sessions = Sessions(store, key or Fernet.generate_key(), district)
    except (ValueError, VueError, TypeError):
        pass

    def sid():
        return request.cookies.get(cookie_name)

    def require_sessions():
        if sessions is None:
            raise StoreError()
        return sessions

    def current_client():
        return require_sessions().client(sid())

    def clear_cookie(response):
        response.delete_cookie(cookie_name, path="/", secure=production, httponly=True, samesite="Lax")
        return response

    @app.before_request
    def check_request():
        # Reject unrecognized hosts, including DNS-rebinding attempts in local development.
        if not origin or request.host.lower() != urlsplit(origin).netloc.lower():
            return jsonify(error="This application origin is not configured."), 400
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            # Allow people to open the site from links in other apps.
            top_level_visit = (request.method in ("GET", "HEAD")
                               and request.path in ("/", "/login")
                               and request.headers.get("Sec-Fetch-Mode") == "navigate"
                               and request.headers.get("Sec-Fetch-Dest") == "document")
            if not top_level_visit:
                return jsonify(error="Cross-site requests are not allowed."), 403
        if request.method == "POST":
            if request.headers.get("Origin") != origin:
                return jsonify(error="Invalid request origin."), 403
            if not request.is_json:
                return jsonify(error="Send a JSON request."), 415

    @app.after_request
    def secure_response(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        if production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(StoreError)
    def storage_unavailable(_error):
        return jsonify(error="Session service is unavailable. Please try again later."), 503

    @app.errorhandler(AuthenticationError)
    def authentication_failed(error):
        response = jsonify(error=str(error))
        response.status_code = 401
        if request.endpoint != "login_submit":
            if sessions:
                sessions.revoke(sid())
            clear_cookie(response)
        return response

    @app.errorhandler(VueError)
    def district_error(error):
        return jsonify(error=str(error)), 502

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify(error="Request is too large."), 413

    @app.get("/")
    def home():
        if not sessions or not sessions.load(sid()):
            return redirect("/login")
        return send_from_directory(ROOT / "templates", "index.html")

    @app.get("/login")
    def login_page():
        if sessions and sessions.load(sid()):
            return redirect("/")
        return send_from_directory(ROOT / "templates", "login.html")

    @app.post("/login")
    def login_submit():
        manager = require_sessions()
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"username", "password", "remember"}:
            return jsonify(error="Enter your StudentVUE username and password."), 400
        username, password = body.get("username"), body.get("password")
        remember = body.get("remember", True)
        if (not isinstance(username, str) or not isinstance(password, str)
                or not username.strip() or not password or len(username) > 256 or len(password) > 1024
                or ":" in username or not isinstance(remember, bool)):
            return jsonify(error="Enter a valid StudentVUE username and password."), 400
        username = username.strip()
        ip = request.remote_addr or "unknown"
        if os.environ.get("VERCEL") == "1":
            # Vercel overwrites this header on incoming requests.
            ip = request.headers.get("X-Vercel-Forwarded-For", "").split(",")[0].strip()
            if not ip:
                raise StoreError()
        ip_key = manager.digest(ip)
        attempts = manager.store.increment("blueledger:rate:ip:" + ip_key, 900)
        account = manager.store.increment("blueledger:rate:account:" +
                                         manager.digest(ip + "\0" + username.lower()), 900)
        if attempts > 20 or account > 8:
            response = jsonify(error="Too many login attempts. Try again in 15 minutes.")
            response.status_code = 429
            response.headers["Retry-After"] = "900"
            return response
        client = client_factory(manager.origin)
        client.login(username, password)
        client.course_history = read_course_history(client.origin, username, password)
        new_sid, ttl = manager.create(client, remember)
        try:
            manager.revoke(sid())
        except StoreError:
            manager.revoke(new_sid)
            raise
        response = jsonify(logged_in=True)
        response.set_cookie(cookie_name, new_sid, max_age=ttl if remember else None,
                            secure=production, httponly=True, samesite="Lax", path="/")
        return response

    @app.post("/logout")
    def logout():
        require_sessions().revoke(sid())
        return clear_cookie(jsonify(logged_in=False))

    @app.get("/health")
    def health():
        return jsonify(status="ok", app="blueledger-web-v1", configured=sessions is not None,
                       logged_in=bool(sessions and sessions.load(sid())))

    @app.get("/dashboard-periods")
    def dashboard_periods():
        client = current_client()
        book = client._gradebook("")
        indices = list(dict.fromkeys(str(p["index"]) for p in book.get("reportingPeriods") or []
                                     if isinstance(p, dict) and str(p.get("index", "")).isdigit()))
        return jsonify(periods=indices or [""], gpas=client.gpas)

    @app.get("/course-history")
    def course_history():
        manager = require_sessions()
        return jsonify(manager.course_history(sid()))

    @app.get("/dashboard-data")
    @app.get("/grades")
    def grades():
        period = request.args.get("period")
        if set(request.args) - {"period"} or (period is not None and not re.fullmatch(r"\d{0,8}", period)):
            return jsonify(error="Invalid reporting period."), 400
        client = current_client()
        # Dashboard requests are split by period to fit serverless execution limits.
        if request.path == "/dashboard-data":
            if period is None:
                return jsonify(error="A reporting period is required."), 400
            data = dashboard_data([client._gradebook(period)])
            return jsonify(require_sessions().attach_history(sid(), period, data))
        if period is None:
            return jsonify(error="Specify a reporting period on the hosted API."), 400
        return jsonify(client.grades(period))

    @app.get("/area")
    @app.get("/document")
    def area():
        name = "document" if request.path == "/document" else request.args.get("name", "")
        document_id = request.args.get("id", "")
        if (name not in ("attendance", "documents", "mail", "schedule", "student", "document")
                or (name == "document" and not re.fullmatch(r"[A-Za-z0-9-]{1,80}", document_id))):
            return jsonify(error="Invalid student area or document ID."), 400
        result = current_client().read_area(name, document_id)
        if name != "document":
            return jsonify(student_area(name, result))
        items = (result.get("studentAttachedDocumentData") or {}).get("documentDatas") or []
        item = next((x for x in items if x.get("documentGU") == document_id), None)
        try:
            content = base64.b64decode(item.get("base64Code", "") if item else "", validate=True)
        except (ValueError, binascii.Error):
            content = b""
        if not content.startswith(b"%PDF-"):
            return jsonify(error="Document is unavailable."), 404
        from io import BytesIO
        return send_file(BytesIO(content), mimetype="application/pdf", as_attachment=True,
                         download_name="student-document.pdf")

    @app.get("/<asset>")
    def asset_file(asset):
        if asset not in ASSETS:
            return jsonify(error="Not found."), 404
        return send_from_directory(ROOT, asset, mimetype=ASSETS[asset])

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("BLUELEDGER_WEB_PORT", "8767")), debug=False)
