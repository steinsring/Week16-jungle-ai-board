from src.providers import get_llm

from ._generation import generate, strings


def suggest_tags(title, body):
    if get_llm().offline:
        words = (
            "퀸",
            "룩",
            "나이트",
            "비숍",
            "체크",
            "포크",
            "캐슬링",
            "오프닝",
            "폰",
            "엔드게임",
            "전술",
            "전략",
        )
        tags = [w for w in words if w in title + body][:4] or ["일반"]
    else:
        tags = strings(
            generate(
                '{"suggested_tags": ["태그"]} 형식으로 체스 주제 태그를 최대 5개 추천하세요.',
                {"title": title, "body": body},
            ).get("suggested_tags")
        )
    return {"suggested_tags": tags[:5]}
