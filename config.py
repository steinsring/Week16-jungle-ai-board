"""Environment configuration shared by the web app and seed command."""
import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "jungle_ai_board")
FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))

# Read this secret only from the repository's .env, never from inherited env vars.
RAON_API_KEY = (dotenv_values(Path(__file__).resolve().parent / ".env").get("RAON_API_KEY") or "").strip()
RAON_BASE_URL = os.getenv("RAON_BASE_URL", "https://raon-api.krafton.ai/v1")
RAON_MODEL = os.getenv("RAON_MODEL", "raon-1-mini")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")
RAG_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "500"))
RAG_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "100"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "4"))
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.85"))
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "5"))
