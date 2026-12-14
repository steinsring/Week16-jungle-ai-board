"""App-scoped post analysis."""

from flask import current_app

from .service import AnalysisService


def init_app(app, *, search, analyze_position):
    app.extensions["analysis"] = AnalysisService(search, analyze_position)


def analyze_post(post_id):
    return current_app.extensions["analysis"].analyze_post(post_id)
