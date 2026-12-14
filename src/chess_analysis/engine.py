"""Run both searches from the original side to move, with no shared engine state."""

import math
import os

import chess
import chess.engine

from src.errors import AppError

from .position import parse_position


def _line(
    engine: chess.engine.SimpleEngine,
    board: chess.Board,
    limit: chess.engine.Limit,
    forced: chess.Move | None = None,
) -> dict:
    info = engine.analyse(board, limit, root_moves=[forced] if forced else None)
    if info["depth"] < limit.depth:
        raise TimeoutError

    # Replay Stockfish's principal variation, including the forced first move.
    moves = info["pv"]
    if not moves or (forced and moves[0] != forced):
        raise chess.engine.EngineError("Unexpected root move")
    replay = board.copy(stack=False)
    for move in moves:
        if move not in replay.legal_moves:
            raise chess.engine.EngineError("Illegal variation")
        replay.push(move)

    score = info["score"].pov(board.turn)
    unit, value = ("mate", score.mate()) if score.is_mate() else ("cp", score.score())
    return {
        "score": {"unit": unit, "value": value},
        "pv_uci": [move.uci() for move in moves],
    }


def analyze_position(fen: str, played_move_uci: str | None = None) -> dict:
    board, move = parse_position(fen, played_move_uci)
    if not any(board.legal_moves):
        raise AppError(
            "NO_LEGAL_MOVES", "경기가 끝나 더 둘 수 있는 수가 없습니다.", field="fen"
        )

    try:
        path = os.getenv("STOCKFISH_PATH") or "stockfish"
        depth = int(os.getenv("STOCKFISH_DEPTH", "14"))
        timeout = float(os.getenv("STOCKFISH_TIMEOUT", "10"))
        if depth < 1 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Invalid engine search limits")

        # A time limit also bounds the python-chess protocol wait if Stockfish hangs.
        limit = chess.engine.Limit(depth=depth, time=timeout)
        with chess.engine.SimpleEngine.popen_uci(path, timeout=3) as engine:
            best = _line(engine, board, limit)
            played = None
            if move:
                played = (
                    best
                    if best["pv_uci"][0] == move.uci()
                    else _line(engine, board, limit, move)
                )
    except TimeoutError as exc:
        raise AppError(
            "TOOL_TIMEOUT", "Stockfish 분석 시간이 초과되었습니다.", status=504
        ) from exc
    except (OSError, chess.engine.EngineError, KeyError, ValueError) as exc:
        raise AppError(
            "ENGINE_UNAVAILABLE",
            "Stockfish 분석을 실행할 수 없습니다. 엔진 설치와 설정을 확인해 주세요.",
            status=503,
        ) from exc

    return {
        "perspective": "white" if board.turn == chess.WHITE else "black",
        "depth": depth,
        "best_line": best,
        "played_line": played,
    }
