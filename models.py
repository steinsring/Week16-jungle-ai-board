import hashlib
import ipaddress
import json
import math
import os
import re
import socket
import ssl
from collections import Counter
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv


RAON_HOST = "raon-api.krafton.ai"
RAON_CHAT_ENDPOINT = "/v1/chat/completions"


class ModelError(Exception):
    pass


def words(text):
    return re.findall(r"[a-z][a-z0-9_-]+|[가-힣0-9]+", text.casefold())


def unit_vector(values):
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values] if length else values


def local_embedding(text):
    tokens = words(text)
    features = Counter()
    for token in tokens:
        features[("word", token)] += 1
        if len(token) >= 2:
            for i in range(len(token) - 1):
                features[("pair", token[i:i + 2])] += 1
    vector = [0.0] * 1024
    for (kind, feature), count in features.items():
        digest = hashlib.blake2b(f"{kind}:{feature}".encode(), digest_size=4).digest()
        position = int.from_bytes(digest[:2], "little") % len(vector)
        sign = 1 if digest[2] % 2 == 0 else -1
        vector[position] += sign * math.sqrt(count) * (2.0 if kind == "word" else 1.0)
    return unit_vector(vector)


RAON_OUTPUT_TOKENS = 4096
RAON_REASONING_TOKENS = 8192


class Models:
    def __init__(self):
        load_dotenv(Path(__file__).with_name(".env"), override=False)
        self.api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.embedding_model = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
        self.chat_model = os.getenv("OPENAI_CHAT_MODEL", "gpt-5-mini")
        self.raon_key = os.getenv("RAON_API_KEY", "").strip()
        self.raon_connect_ip = os.getenv("RAON_CONNECT_IP", "").strip()
        self.mode = "raon" if self.raon_key else ("openai" if self.api_key else "local")
        self.uses_local_embeddings = self.mode != "openai"
        identity = "local-ngram-v1" if self.uses_local_embeddings else f"{self.base_url}:{self.embedding_model}"
        self.index_key = hashlib.sha256(identity.encode()).hexdigest()[:16]
        self.min_similarity = 0.17 if self.uses_local_embeddings else 0.32

    def request(self, endpoint, payload, *, raon=False):
        provider = "Raon" if raon else "OpenAI"
        key = self.raon_key if raon else self.api_key
        base_url = f"https://{RAON_HOST}" if raon else self.base_url
        request = Request(
            base_url + endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        try:
            try:
                with urlopen(request, timeout=25) as response:
                    return json.load(response)
            except URLError as error:
                if raon and self.raon_connect_ip and isinstance(error.reason, socket.gaierror):
                    return self.request_raon_at_ip(request)
                raise
        except HTTPError as error:
            raise ModelError(f"{provider} API 요청이 실패했어요 (HTTP {error.code}).") from error
        except (OSError, HTTPException, ValueError) as error:
            raise ModelError(f"{provider} API 응답을 받을 수 없어요.") from error

    def request_raon_at_ip(self, request):
        address = str(ipaddress.ip_address(self.raon_connect_ip))
        context = ssl.create_default_context()
        connection = HTTPSConnection(RAON_HOST, timeout=25, context=context)
        try:
            with socket.create_connection((address, 443), timeout=25) as tcp:
                connection.sock = context.wrap_socket(tcp, server_hostname=RAON_HOST)
                connection.request("POST", request.selector, body=request.data, headers=dict(request.header_items()))
                with connection.getresponse() as response:
                    if not 200 <= response.status < 300:
                        raise ModelError(f"Raon API 요청이 실패했어요 (HTTP {response.status}).")
                    return json.load(response)
        finally:
            connection.close()

    def embed(self, texts):
        if self.uses_local_embeddings:
            return [local_embedding(text) for text in texts]
        if not texts:
            return []
        try:
            response = self.request("/embeddings", {"model": self.embedding_model, "input": texts})
            items = sorted(response["data"], key=lambda item: item["index"])
            vectors = [unit_vector(item["embedding"]) for item in items]
            if len(vectors) != len(texts) or not vectors[0] or any(
                len(vector) != len(vectors[0]) for vector in vectors
            ):
                raise ValueError("invalid embedding shape")
            return vectors
        except (KeyError, TypeError, ValueError, IndexError) as error:
            raise ModelError("임베딩 응답을 읽을 수 없어요.") from error

    def generate(self, instructions, data, *, reasoning_effort="none"):
        if self.mode == "local":
            return None
        if self.mode == "raon":
            response = self.request(RAON_CHAT_ENDPOINT, {
                "model": "raon-1-mini",
                "messages": [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
                ],
                "reasoning_effort": reasoning_effort,
                "max_tokens": RAON_REASONING_TOKENS if reasoning_effort != "none" else RAON_OUTPUT_TOKENS,
            }, raon=True)
            try:
                answer = response["choices"][0]["message"]["content"]
            except (KeyError, TypeError, IndexError) as error:
                raise ModelError("Raon의 답변 형식을 읽을 수 없어요.") from error
            if not isinstance(answer, str) or not answer.strip():
                raise ModelError("Raon이 답변을 반환하지 않았어요.")
            return answer.strip()
        response = self.request("/responses", {
            "model": self.chat_model,
            "instructions": instructions,
            "input": json.dumps(data, ensure_ascii=False),
            "max_output_tokens": 2000,
            "store": False,
        })
        try:
            parts = [
                content["text"]
                for item in response["output"] if item["type"] == "message"
                for content in item["content"] if content["type"] == "output_text"
            ]
            answer = "\n".join(parts).strip()
        except (KeyError, TypeError) as error:
            raise ModelError("모델의 답변 형식을 읽을 수 없어요.") from error
        if not answer:
            raise ModelError("모델이 답변을 반환하지 않았어요.")
        return answer

    def select_song_tools(self, messages, tools, *, required):
        payload = {
            "model": "raon-1-mini", "messages": messages,
            "reasoning_effort": "medium", "max_tokens": RAON_REASONING_TOKENS,
        }
        if tools:
            payload.update(tools=tools, tool_choice="required" if required else "auto", parallel_tool_calls=True)
        response = self.request(RAON_CHAT_ENDPOINT, payload, raon=True)
        try:
            return response["choices"][0]["message"]
        except (KeyError, TypeError, IndexError) as error:
            raise ModelError("Raon의 곡 검색 도구 요청을 읽을 수 없어요.") from error

    def revise_song_answer(self, messages, source_ids):
        """A single structured retry. Only the caller's source IDs are admissible."""
        claim = {"type": "object", "properties": {
            "text": {"type": "string", "description": "검색 근거로 확인한 한국어 문단. 인용 번호는 별도 필드에만 넣는다."},
            "citations": {"type": "array", "items": {"type": "integer", "enum": source_ids}, "minItems": 1}},
            "required": ["text", "citations"], "additionalProperties": False}
        tool = {"type": "function", "function": {"name": "submit_answer", "description": "근거가 있는 최종 답변 제출",
                "parameters": {"type": "object", "properties": {"claims": {"type": "array", "items": claim}},
                               "required": ["claims"], "additionalProperties": False}}}
        reply = self.select_song_tools(messages, [tool], required=True)
        try:
            claims = json.loads(reply["tool_calls"][0]["function"]["arguments"], strict=False)["claims"]
            paragraphs = []
            for claim in claims:
                refs = claim["citations"]
                if not refs or not all(type(n) is int and n in source_ids for n in refs):
                    return None
                text = claim["text"].strip()
                for ref in refs:
                    text = re.sub(rf"\s*(?:\(\[{ref}\]\)|\[{ref}\])(?=[.!?。]?\s*$)", "", text)
                if not text:
                    return None
                paragraphs.append(text + " " + "".join(f"[{n}]" for n in dict.fromkeys(refs)))
            return "\n\n".join(paragraphs)
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            return None
