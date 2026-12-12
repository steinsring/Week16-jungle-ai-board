from flask import Blueprint, jsonify, request

from services import post_service

posts_bp = Blueprint("posts", __name__, url_prefix="/api/posts")


def _payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("JSON 객체를 보내 주세요.")
    return data


@posts_bp.errorhandler(ValueError)
def invalid_input(error):
    return jsonify(error=str(error)), 400


@posts_bp.errorhandler(post_service.PostNotFoundError)
def missing_post(error):
    return jsonify(error=str(error)), 404


@posts_bp.get("")
def index():
    return jsonify(post_service.list_posts(request.args.get("q", ""), request.args.get("tag", "")))


@posts_bp.get("/<post_id>")
def detail(post_id):
    return jsonify(post=post_service.get_post(post_id))


@posts_bp.post("")
def create():
    data = _payload()
    post = post_service.create_post(data.get("title", ""), data.get("body", ""),
                                    data.get("author", ""), data.get("tags", []))
    return jsonify(post=post), 201


@posts_bp.post("/<post_id>/comments")
def comment(post_id):
    data = _payload()
    return jsonify(post_service.add_comment(post_id, data.get("body", ""), data.get("author", ""))), 201
