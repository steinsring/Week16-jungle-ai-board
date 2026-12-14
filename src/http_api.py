from flask import request

from src.errors import AppError


def success(data):
    return {"success": True, "data": data, "error": None}


def fields(required, optional=()):
    data = request.get_json()
    if not isinstance(data, dict):
        raise AppError("INVALID_ARGUMENT", "JSON 객체를 보내 주세요.")
    for field in required:
        if field not in data:
            raise AppError(
                "INVALID_ARGUMENT", "필수 항목을 입력해 주세요.", field=field
            )
    for field in data:
        if field not in required and field not in optional:
            raise AppError("INVALID_ARGUMENT", "지원하지 않는 항목입니다.", field=field)
    return data
