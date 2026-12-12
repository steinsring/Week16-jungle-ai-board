"""Run with python app.py after installing requirements and seeding MongoDB."""
from flask import Flask, jsonify
from pymongo.errors import PyMongoError

from config import FLASK_PORT
from routes.ai import ai_bp
from routes.pages import pages_bp
from routes.posts import posts_bp


def create_app():
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.register_blueprint(pages_bp)
    app.register_blueprint(posts_bp)
    app.register_blueprint(ai_bp)

    @app.errorhandler(PyMongoError)
    def database_unavailable(error):
        app.logger.error("MongoDB operation failed: %s", error)
        return jsonify(error="데이터베이스에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요."), 503

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=FLASK_PORT)
