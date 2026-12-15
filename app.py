import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import click
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from markdown_it import MarkdownIt
from werkzeug.exceptions import HTTPException

from artist_names import sync_aliases
from chat import BOARD_TASKS, chat_turn
from database import connect_database
from models import ModelError
from seed import seed_posts
from score_vectors import index_scores
from score_video import load_score_clip
from services import create_services
from song_catalog import SongCatalog
from song_agent import SongAgent
from song_tools import RECOMMENDATIONS
from song_source import SongSource
from tools import POST_ID, ToolError, validate_arguments


answer_markdown = MarkdownIt("js-default", {"breaks": True})


def ai_response(result):
    return jsonify(**result, answer_html=answer_markdown.render(result["answer"]))


def read_payload():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, "JSON 객체를 보내 주세요.")
    return payload


def read_text(payload, key, label, max_chars):
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        abort(400, f"{label}에 내용을 입력해 주세요.")
    value = value.strip()
    if len(value) > max_chars:
        abort(400, f"{label}은(는) {max_chars}자까지 입력할 수 있어요.")
    return value


def read_tags(payload):
    tags = payload.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 10:
        abort(400, "태그는 최대 10개까지 배열로 보내 주세요.")
    if any(not isinstance(tag, str) or not 1 <= len(tag.strip()) <= 32 for tag in tags):
        abort(400, "각 태그는 1~32자의 문자열이어야 해요.")
    return list(dict.fromkeys(tag.strip() for tag in tags))


def previous_posts(database, ids, history):
    """Restore the song behind a board reply even when the player still shows an older answer."""
    if not ids:
        return []
    with database.connection() as conn:
        rows = {row["id"]: row for row in conn.execute(
            f"""SELECT p.id, p.title, t.song_id FROM posts p
                LEFT JOIN song_threads t ON t.post_id = p.id
                WHERE p.id IN ({','.join('?' for _ in ids)})""", ids)}
    if history and not history[-1]["songs"] and len(rows) == 1:
        song = next(iter(rows.values()))["song_id"]
        if song:
            history[-1]["songs"] = [song]
            if (history[-1].get("listening") or {}).get("song") != song:
                history[-1].pop("listening", None)
    return [{"id": key, "title": rows[key]["title"]} for key in ids if key in rows]


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    app.json.ensure_ascii = False

    database = connect_database()
    board, rag, _, agent = create_services(database)
    songs = SongCatalog(database)
    song_agent = SongAgent(songs, rag.models)
    covers = json.loads((Path(app.static_folder) / "covers.json").read_text(encoding="utf-8"))
    app.jinja_env.globals["covers"] = covers
    app.jinja_env.filters["music_markdown"] = answer_markdown.render

    @app.cli.command("seed")
    def seed():
        """Load the board sample data."""
        count = seed_posts(database)
        with database.connection() as connection:
            total = connection.execute("SELECT count(*) FROM posts").fetchone()[0]
        click.echo(f"게시글 {count}개를 추가했어요. 현재 {total}개입니다.")

    @app.cli.command("sync-artist-aliases")
    def sync_artist_aliases():
        """Refresh the optional public alias index independently of song imports."""
        url = os.environ.get("SONG_ARTIST_INDEX_URL", "").strip()
        if url:
            try:
                count = sync_aliases(url)
                click.echo(f"공개 별칭 갱신 대상 {count}명. 나머지는 기존 별칭을 유지합니다.")
            except (OSError, ValueError):
                click.echo("아티스트 목록을 받지 못해 기존 별칭을 유지합니다.", err=True)
        else:
            click.echo("별칭 주소가 설정되지 않아 기존 별칭을 유지합니다.")

    @app.cli.command("import-songs")
    @click.option("--base-url", envvar="SONG_SOURCE_BASE_URL", required=True, help="공개 곡 API의 기본 URL")
    def import_songs(base_url):
        """Import public songs and index their lyrics and descriptions."""
        try:
            snapshot = SongSource(base_url).fetch()
            imported, chunks = songs.import_songs(snapshot["songs"])
        except (OSError, RuntimeError, ValueError) as error:
            raise click.ClickException(str(error)) from error
        click.get_current_context().invoke(sync_artist_aliases)
        click.echo(f"공개 곡 {len(snapshot['songs'])}개 확인, {imported}곡과 벡터 {chunks}개 저장")

    @app.cli.command("sync-song-posts")
    def sync_song_posts():
        """Publish the local catalog as linked posts without contacting the catalog API."""
        count, chunks = songs.sync_posts()
        click.echo(f"게시글 {count}개를 동기화하고 검색 문단 {chunks}개를 저장했어요.")

    @app.cli.command("index-scores")
    @click.option("--base-url", envvar="SONG_SOURCE_BASE_URL", required=True, help="공개 곡 API의 기본 URL")
    @click.option("--song-id", help="곡 하나만 선택할 때 사용하는 공개 곡 ID")
    @click.option("--references", type=click.Path(exists=True, dir_okay=False, path_type=Path), help="공개 판본 조회 결과 JSON")
    def import_score_vectors(base_url, song_id, references):
        """Index harmony and instrument vectors from public score editions."""
        try:
            source = SongSource(base_url)
            with database.connection() as connection:
                known_ids = [row[0] for row in connection.execute("SELECT id FROM songs ORDER BY id")]
            if song_id:
                if song_id not in known_ids:
                    raise click.ClickException("곡 목록에서 해당 곡 ID를 찾을 수 없어요.")
                known_ids = [song_id]
            if references:
                allowed = set(known_ids)
                refs = [ref for ref in json.loads(references.read_text(encoding="utf-8")) if ref["song_id"] in allowed]
            else:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    refs = [ref for group in pool.map(source.fetch_score_references, known_ids) for ref in group]
            click.echo(f"공개 악보 {len(refs)}개를 확인했어요.")
            imported, analyzed, skipped, failed, bars = index_scores(database, source, refs, click.echo)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
            raise click.ClickException(str(error)) from error
        click.echo(f"판본 {imported}개와 마디 {bars}개를 저장했어요. 악보 분석 {analyzed}개, 기존 {skipped}개, 실패 {failed}개.")
        if failed:
            raise click.ClickException("가져오지 못한 판본이 있어요. 같은 명령으로 다시 시도할 수 있어요.")

    def get_post_or_404(post_id):
        post = board.get_post(post_id)
        if post is None:
            abort(404, "게시글을 찾을 수 없어요.")
        return post

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return render_template("error.html", message=error.description), error.code

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.warning("SQLite 요청 실패 (%s)", type(error).__name__)
        message = "게시판 DB 요청을 처리할 수 없어요. SQLite 파일과 저장 경로를 확인해 주세요."
        if request.path.startswith("/api/"):
            return jsonify(error=message), 503
        return render_template("error.html", message=message), 503

    @app.errorhandler(ModelError)
    def model_error(error):
        return jsonify(error=str(error)), 502

    @app.get("/board")
    def index():
        query = request.args.get("q", "").strip()[:160]
        posts = board.list_posts(query)
        pages = max(1, (len(posts) + 19) // 20)
        page = min(pages, max(1, request.args.get("page", 1, type=int)))
        return render_template("index.html", posts=posts[(page-1)*20:page*20], page=page,
                               pages=pages, query=query, total=len(posts))

    @app.get("/posts/new")
    def new_post():
        return render_template("new.html")

    @app.get("/posts/<post_id>")
    def post_detail(post_id):
        return render_template("post.html", post=get_post_or_404(post_id))

    @app.get("/assistant")
    def assistant():
        return render_template("assistant.html", mode=rag.models.mode)

    @app.get("/songs")
    def old_library():
        return redirect(url_for("song_chat"))

    @app.get("/songs/<path:song_id>")
    def song_detail(song_id):
        song = songs.get_song(song_id)
        if song is None:
            abort(404, "곡을 찾을 수 없어요.")
        description = answer_markdown.render(song["description"] or song["summary"])
        return render_template("song.html", song=song, description=description)

    @app.get("/")
    @app.get("/chat")
    def song_chat():
        return render_template("chat.html")

    @app.get("/api/songs")
    def list_songs():
        return jsonify(songs.list_songs(request.args.get("q", "").strip()[:160]))

    @app.get("/api/songs/<path:song_id>/video")
    def song_video(song_id):
        if songs.get_song(song_id) is None:
            abort(404, "곡을 찾을 수 없어요.")
        base_url = os.environ.get("SONG_SOURCE_BASE_URL", "").strip()
        if not base_url:
            abort(503, "공개 곡 API 주소를 설정해 주세요.")
        try:
            source = SongSource(base_url)
            clip = request.args.get("clip")
            tracks = request.args.get("tracks") == "1"
            if clip is not None:
                if len(clip) > 8192:
                    abort(400, "악보 위치를 확인해 주세요.")
                try:
                    position = json.loads(clip)
                except ValueError:
                    abort(400, "악보 위치를 확인해 주세요.")
                if not isinstance(position, dict):
                    abort(400, "악보 위치를 확인해 주세요.")
                return jsonify(load_score_clip(database, source, song_id, position, tracks=tracks))
            if tracks:
                result = load_score_clip(database, source, song_id, None, tracks=True)
                if result.get("video_id"):
                    return jsonify(result)
            video_id = source.fetch_video_id(song_id)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            abort(502, "공개 곡 API에서 영상 정보를 가져오지 못했어요.")
        return jsonify(video_id=video_id)

    @app.post("/api/chat", endpoint="chat")
    @app.post("/api/songs/ask")
    def ask_songs():
        payload = read_payload()
        question = read_text(payload, "question", "질문", 2500)
        context = payload.get("context", [])
        if not isinstance(context, list) or len(context) > 2:
            abort(400, "이어지는 대화는 최근 두 문답까지 보낼 수 있어요.")
        history = []
        for turn in context:
            if not isinstance(turn, dict):
                abort(400, "이전 대화 형식을 확인해 주세요.")
            ids = turn.get("songs", [])
            if not isinstance(ids, list) or len(ids) > 8 or not all(isinstance(i, str) and len(i) <= 160 for i in ids):
                abort(400, "최근 곡 목록을 확인해 주세요.")
            history.append({"question": read_text(turn, "question", "이전 질문", 2500),
                            "answer": read_text(turn, "answer", "이전 답변", 1000), "songs": ids})
            if turn.get("recommendation") is not None:
                try:
                    schema = song_agent.tools.specs[RECOMMENDATIONS]["inputSchema"]
                    history[-1]["recommendation"] = validate_arguments(schema, turn["recommendation"])
                except ToolError as error:
                    abort(400, str(error))
            comparison = turn.get("comparison")
            if comparison is not None:
                pair = comparison.get("pair") if isinstance(comparison, dict) else None
                if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                        or not all(isinstance(i, str) and 0 < len(i) <= 160 for i in pair)
                        or comparison.get("kind") not in ("chords", "pattern", "melody", "vocal_difficulty")):
                    abort(400, "이전 비교의 기준곡과 비교곡을 확인해 주세요.")
                history[-1]["comparison"] = {"kind": comparison["kind"], "pair": pair}
        listening = payload.get("listening")
        if history and isinstance(listening, dict):
            selected = listening.get("song")
            pair = listening.get("pair", [])
            if (not isinstance(selected, str) or len(selected) > 160 or not isinstance(pair, list)
                    or len(pair) > 2 or not all(isinstance(i, str) and len(i) <= 160 for i in pair)):
                abort(400, "재생 중인 곡을 확인해 주세요.")
            bar = listening.get("bar")
            part = listening.get("part")
            history[-1]["listening"] = {"song": selected, "pair": pair,
                "bar": bar if type(bar) is int and 0 <= bar <= 10000 else None,
                "part": part[:40] if isinstance(part, str) else None}
        try:
            if request.endpoint == "chat":
                task = payload.get("task")
                post_id = payload.get("post_id")
                if task is not None and (not isinstance(task, str) or task not in BOARD_TASKS):
                    abort(400, "게시판 작업을 확인해 주세요.")
                if post_id is not None:
                    try:
                        validate_arguments({"properties": {"post_id": POST_ID}, "required": []}, {"post_id": post_id})
                    except ToolError as error:
                        abort(400, str(error))
                ids = payload.get("posts", [])
                if not isinstance(ids, list) or len(ids) > 10 or not all(isinstance(i, str) and len(i) == 24 for i in ids):
                    abort(400, "이전 게시글 목록을 확인해 주세요.")
                posts = previous_posts(database, ids, history)
                return ai_response(chat_turn(agent, song_agent, question, history, posts, task, post_id))
            return ai_response(song_agent.run(question, history=history))
        except RuntimeError as error:
            abort(503, str(error))

    @app.get("/api/posts")
    def list_posts():
        return jsonify(board.list_posts(request.args.get("q", "").strip()[:160]))

    @app.get("/api/posts/<post_id>")
    def get_post(post_id):
        return jsonify(get_post_or_404(post_id))

    @app.post("/api/posts")
    def create_post():
        payload = read_payload()
        post = board.create_post(
            title=read_text(payload, "title", "제목", 120),
            body=read_text(payload, "body", "본문", 20000),
            author=read_text(payload, "author", "작성자", 40),
            tags=read_tags(payload),
        )
        return jsonify(post), 201, {"Location": url_for("get_post", post_id=post["id"])}

    @app.post("/api/posts/<post_id>/comments")
    def add_comment(post_id):
        payload = read_payload()
        comment = board.add_comment(
            post_id,
            author=read_text(payload, "author", "작성자", 40),
            body=read_text(payload, "body", "댓글", 3000),
        )
        if comment is None:
            abort(404, "게시글을 찾을 수 없어요.")
        return jsonify(comment), 201

    @app.post("/api/rag/ask")
    def ask_rag():
        question = read_text(read_payload(), "question", "질문", 2500)
        return ai_response(rag.ask(question))

    @app.post("/api/agent/run")
    def run_agent():
        payload = read_payload()
        text = read_text(payload, "request", "요청", 2500)
        post_id = payload.get("post_id")
        if post_id is not None:
            try:
                validate_arguments({"properties": {"post_id": POST_ID}, "required": []}, {"post_id": post_id})
            except ToolError as error:
                abort(400, str(error))
        draft = payload.get("draft")
        if draft is not None:
            if not isinstance(draft, dict):
                abort(400, "글 초안은 JSON 객체여야 해요.")
            body = read_text(draft, "body", "본문", 20000)
            title = draft.get("title", "")
            if not isinstance(title, str) or len(title.strip()) > 120:
                abort(400, "제목은 120자까지 입력할 수 있어요.")
            draft = {"body": body}
            if title.strip():
                draft["title"] = title.strip()
        return ai_response(agent.run(text, post_id, draft))

    return app
