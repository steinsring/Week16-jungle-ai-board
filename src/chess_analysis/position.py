import chess

from src.errors import AppError


def parse_position(
    fen: str, played_move_uci: str | None
) -> tuple[chess.Board, chess.Move | None]:
    # python-chess accepts partial FENs and fills in missing fields, including turn.
    fields = fen.split() if isinstance(fen, str) else []
    if len(fields) != 6:
        raise AppError(
            "INVALID_FEN",
            "기물 배치부터 수 번호까지 여섯 항목이 모두 있는 FEN을 입력해 주세요.",
            field="fen",
        )
    try:
        board = chess.Board(fen)
    except ValueError as exc:
        raise AppError(
            "INVALID_FEN",
            "FEN의 기물 배치, 차례, 캐슬링, 앙파상과 수 번호를 확인해 주세요.",
            field="fen",
        ) from exc

    # A standard FEN keeps the en passant target even when no pawn can capture.
    if not board.is_valid() or board.fen(en_passant="fen") != " ".join(fields):
        raise AppError(
            "INVALID_FEN",
            "양쪽 킹의 위치와 체크 상태, 캐슬링과 앙파상 정보를 확인해 주세요.",
            field="fen",
        )

    if played_move_uci is None:
        return board, None
    try:
        if not isinstance(played_move_uci, str):
            raise ValueError
        move = chess.Move.from_uci(played_move_uci)
    except ValueError as exc:
        raise AppError(
            "ILLEGAL_MOVE",
            "실제 수는 e2e4 또는 a7a8q 같은 UCI 형식으로 입력해 주세요.",
            field="played_move_uci",
        ) from exc
    if move not in board.legal_moves:
        raise AppError(
            "ILLEGAL_MOVE",
            "해당 포지션에서 둘 수 없는 수입니다.",
            field="played_move_uci",
        )
    return board, move


def validate_position(fen: str, played_move_uci: str | None = None) -> None:
    parse_position(fen, played_move_uci)


def preview_position(fen: str, played_move_uci: str | None = None) -> dict:
    board, move = parse_position(fen, played_move_uci)
    preview = {
        "fen": board.fen(en_passant="fen"),
        "legal_moves": [candidate.uci() for candidate in board.legal_moves],
    }
    if move:
        board.push(move)
        preview["after_fen"] = board.fen(en_passant="fen")
    return preview
