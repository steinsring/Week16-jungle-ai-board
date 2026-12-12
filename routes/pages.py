from flask import Blueprint, render_template

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/")
def index():
    return render_template("index.html")


@pages_bp.get("/posts/<post_id>")
def detail(post_id):
    return render_template("detail.html", post_id=post_id)


@pages_bp.get("/write")
def write():
    return render_template("write.html")


@pages_bp.get("/assistant")
def assistant():
    return render_template("assistant.html")
