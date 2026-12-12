"""Index all posts: python db/index_rag.py from the repository root."""
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.rag_service import reindex_all_posts


if __name__ == "__main__":
    result = reindex_all_posts()
    print(f"인덱싱 완료: 게시글 {result['posts']}건 / 청크 {result['chunks']}개")
