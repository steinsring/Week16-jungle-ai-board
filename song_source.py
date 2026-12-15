import gzip
import hashlib
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen


CATALOG_PATH = "/api/v1/songs/_registered?sitemap=public"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_SCORE_BYTES = 64 * 1024 * 1024


def _text(value):
    return value.strip() if isinstance(value, str) else ""


class SongSource:
    def __init__(self, base_url):
        origin = urlsplit(base_url)
        if (origin.scheme not in {"https", "http"} or not origin.hostname
                or origin.username is not None or origin.path not in {"", "/"}
                or origin.query or origin.fragment):
            raise ValueError("곡 API의 기본 URL을 입력해 주세요.")
        self.base_url = base_url.rstrip("/")

    def _request(self, path, read, *, allow_missing=False, timeout=20, attempts=3, accept_encoding="identity"):
        request = Request(self.base_url + path, headers={
            "Accept": "application/json", "User-Agent": "Week17SongCatalog/1.0",
            "Accept-Encoding": accept_encoding,
        })
        for attempt in range(attempts):
            delay = 1 << attempt
            try:
                with urlopen(request, timeout=timeout) as response:
                    return read(response)
            except HTTPError as error:
                status = error.code
                retry_after = error.headers.get("Retry-After", "")
                error.close()
                if status == 404 and allow_missing:
                    return None
                if status not in RETRYABLE_STATUS or attempt == attempts - 1:
                    raise RuntimeError(f"곡 API 요청 실패 (HTTP {status}): {path}") from None
                if retry_after.isdecimal():
                    delay = min(60, int(retry_after))
            except (URLError, TimeoutError) as error:
                if attempt == attempts - 1:
                    raise RuntimeError(f"곡 API 연결 실패 ({type(error).__name__}): {path}") from None
            sleep(delay)

    def _get_json(self, path, **options):
        return self._request(path, json.load, **options)

    def _fetch_song(self, row):
        song_id = row["id"]
        slug = _text(row.get("routeSlug")) or song_id
        identifier = quote(song_id, safe="")
        payload = self._get_json(f"/api/v1/songs/{identifier}/metadata", allow_missing=True)
        metadata = {} if payload is None else payload["metadata"]
        lyrics = _text(metadata.get("lyrics"))
        language = _text(metadata.get("lyricsLanguage")) or "und"
        return {
            "id": song_id,
            "aliases": metadata.get("searchAliases"),
            "title": _text(metadata.get("title")) or slug,
            "artist": _text(metadata.get("artist")),
            "description": _text(metadata.get("markdownContent")),
            "summary": _text(metadata.get("summary")),
            "lyrics": [{"language": language, "text": lyrics}] if lyrics else [],
            "modified_at": _text(row.get("modifiedAt")),
            "source_path": "/songs/" + quote(slug, safe=""),
        }

    def fetch(self):
        rows = self._get_json(CATALOG_PATH)["songs"]
        indexed = {row["id"]: row for row in rows}
        with ThreadPoolExecutor(max_workers=4) as workers:
            return {"songs": list(workers.map(self._fetch_song, indexed.values()))}

    def fetch_video_id(self, song_id):
        identifier = quote(song_id, safe="")
        payload = self._get_json(f"/api/v1/songs/{identifier}/scores", allow_missing=True, timeout=5, attempts=1)
        if payload is None:
            return None
        for score in payload["song"]["scores"]:
            video_id = _text((score.get("video") or {}).get("videoId"))
            if score.get("visibility") == "public" and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                return video_id
        return None

    def fetch_score_video(self, song_id, score_id):
        path = f"/api/v1/songs/{quote(song_id, safe='')}/scores/{quote(score_id, safe='')}"
        payload = self._get_json(path, allow_missing=True, timeout=5, attempts=1)
        if payload is None or payload["score"].get("visibility") != "public":
            return None
        video = payload["score"].get("video") or {}
        return video if re.fullmatch(r"[A-Za-z0-9_-]{11}", _text(video.get("videoId"))) else None

    def fetch_score_references(self, song_id):
        identifier = quote(song_id, safe="")
        payload = self._get_json(f"/api/v1/songs/{identifier}/scores", allow_missing=True)
        if payload is None:
            return []
        return [
            {
                "song_id": song_id,
                "score_id": score["id"],
                "model_id": _text(score.get("modelId")),
                "model_sha": _text(score.get("modelSHA")).lower(),
                "title": _text(score.get("title")),
                "model_path": _text(score.get("modelUrl")),
                "parts": score.get("parts") or [],
            }
            for score in payload["song"]["scores"] if score.get("visibility") == "public"
        ]

    def fetch_score_model(self, reference, *, timeout=20, attempts=3):
        song_id = quote(reference["song_id"], safe="")
        score_id = quote(reference["score_id"], safe="")
        path = f"/api/v1/songs/{song_id}/scores/{score_id}/model"
        candidate = urlsplit(reference["model_path"])
        candidate_segments = tuple(unquote(segment) for segment in candidate.path.split("/"))
        expected_segments = tuple(unquote(segment) for segment in path.split("/"))
        if (candidate.scheme or candidate.netloc or candidate.query or candidate.fragment
                or candidate_segments != expected_segments
                or not re.fullmatch(r"[0-9a-f]{64}", reference["model_sha"])):
            raise ValueError("공개 악보의 경로나 모델 해시가 올바르지 않아요.")

        def read(response):
            payload = response.read(MAX_SCORE_BYTES + 1)
            if len(payload) > MAX_SCORE_BYTES:
                raise ValueError("악보 파일이 너무 커요.")
            # The API may gzip the score file itself or gzip it during transfer.
            while payload.startswith(b"\x1f\x8b"):
                with gzip.GzipFile(fileobj=io.BytesIO(payload)) as archive:
                    decoded = archive.read(MAX_SCORE_BYTES + 1)
                if len(decoded) > MAX_SCORE_BYTES:
                    raise ValueError("압축된 악보 파일을 읽을 수 없어요.")
                payload = decoded
            if hashlib.sha256(payload).hexdigest() != reference["model_sha"]:
                raise ValueError("악보 모델이 다운로드 도중 바뀌었어요. 판본을 다시 조회해 주세요.")
            return json.loads(payload)

        return self._request(path, read, timeout=timeout, attempts=attempts, accept_encoding="gzip")

