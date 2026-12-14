"""Flask application factory for WhyBlunder."""

import os
from pathlib import Path

from flask import Flask, request
from werkzeug.exceptions import HTTPException

from src import db
from src.errors import AppError


def create_app(config=None):
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
        static_url_path="/static",
    )
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "whyblunder.sqlite3",
        ENABLE_AI=True,
        MAX_CONTENT_LENGTH=1024 * 1024,
        GEMINI_API_KEY=os.getenv("GEMINI_API_KEY", ""),
        LLM_MODEL=os.getenv("LLM_MODEL") or "gemini-3.5-flash-lite",
        OFFLINE=os.getenv("WHYBLUNDER_OFFLINE", "").lower() in {"1", "yes", "true"},
    )
    if config is not None:
        app.config.update(config)
    if not app.config["GEMINI_API_KEY"]:
        app.config["OFFLINE"] = True
    db.init_app(app)

    from src.posts import bp

    app.register_blueprint(bp)
    if app.config["ENABLE_AI"]:
        from src.ai import bp as ai_bp

        from src.rag import index_post

        app.config.setdefault("INDEX_POST", index_post)
        app.register_blueprint(ai_bp)

    @app.errorhandler(AppError)
    def application_error(error):
        return {"success": False, "data": None, "error": error.as_dict()}, error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        if not request.path.startswith("/api/"):
            return error
        messages = {
            400: "요청 형식을 확인해 주세요.",
            404: "요청한 경로를 찾을 수 없습니다.",
            405: "지원하지 않는 요청 방식입니다.",
            413: "요청 크기가 너무 큽니다.",
            415: "JSON 형식으로 요청해 주세요.",
        }
        message = messages.get(error.code, "요청을 처리하지 못했습니다.")
        code = "INTERNAL_ERROR" if error.code >= 500 else "INVALID_ARGUMENT"
        response = error.get_response()
        response.data = app.json.dumps(
            {
                "success": False,
                "data": None,
                "error": {"code": code, "message": message},
            }
        )
        response.content_type = "application/json"
        return response

    return app
