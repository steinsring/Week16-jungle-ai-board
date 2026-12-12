"""Connection infrastructure; application queries live in post_service."""
from functools import lru_cache

from pymongo import MongoClient

from config import MONGO_DB_NAME, MONGO_URI


@lru_cache(maxsize=1)
def _get_client():
    return MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)


@lru_cache(maxsize=1)
def get_posts_collection():
    collection = _get_client()[MONGO_DB_NAME]["posts"]
    collection.create_index("id", unique=True)
    return collection


@lru_cache(maxsize=1)
def get_post_chunks_collection():
    collection = _get_client()[MONGO_DB_NAME]["post_chunks"]
    collection.create_index("chunk_id", unique=True)
    collection.create_index("post_id")
    return collection


@lru_cache(maxsize=1)
def get_tool_logs_collection():
    collection = _get_client()[MONGO_DB_NAME]["tool_logs"]
    collection.create_index("called_at")
    collection.create_index("tool_name")
    return collection


@lru_cache(maxsize=1)
def get_agent_logs_collection():
    collection = _get_client()[MONGO_DB_NAME]["agent_logs"]
    collection.create_index("created_at")
    collection.create_index("request_type")
    return collection
