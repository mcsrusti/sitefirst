"""SITEFIRST Flask API."""

from __future__ import annotations

import logging
import os
from datetime import timedelta

from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import RequestEntityTooLarge

from config import MAX_UPLOAD_BYTES, ensure_dirs, secret_key
from database import init_db


def create_app() -> Flask:
    ensure_dirs()
    init_db()
    app = Flask(__name__)
    app.secret_key = secret_key()
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)
    CORS(app, resources={r"/api/*": {"origins": "*"}}, supports_credentials=True)

    from routes.util import api
    import routes.admin  # noqa: F401
    import routes.auth  # noqa: F401
    import routes.catalog  # noqa: F401
    import routes.inspections  # noqa: F401
    import routes.meta  # noqa: F401
    import routes.notifications  # noqa: F401
    import routes.qr  # noqa: F401
    import routes.reports  # noqa: F401
    import routes.videos  # noqa: F401

    app.register_blueprint(api)

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_exc):
        return jsonify({"error": "File exceeds the 2 GB upload limit."}), 413

    @app.errorhandler(404)
    def missing(_exc):
        return jsonify({"error": "Not found."}), 404

    @app.errorhandler(500)
    def crashed(_exc):
        logging.getLogger("sitefirst").exception("Unhandled server error")
        return jsonify({"error": "The server hit an unexpected error."}), 500

    if os.environ.get("SITEFIRST_WORKER", "1") != "0":
        from services.jobs import start_worker

        start_worker()
    return app


app = create_app()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("SITEFIRST_PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
