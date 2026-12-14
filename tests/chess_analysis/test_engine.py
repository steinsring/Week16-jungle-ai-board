import os
import shutil

import chess
import chess.engine
import pytest

from src.chess_analysis import analyze_position, preview_position
from src.errors import AppError


def after_moves(*moves):
    board = chess.Board()
    for move in moves:
        board.push_uci(move)
    return board.fen()


@pytest.fixture
def stockfish(monkeypatch):
    if not shutil.which(os.getenv("STOCKFISH_PATH") or "stockfish"):
        pytest.skip("Install Stockfish or set STOCKFISH_PATH")
    monkeypatch.setenv("STOCKFISH_DEPTH", "8")
    monkeypatch.setenv("STOCKFISH_TIMEOUT", "10")


def test_forced_line_includes_actual_move_and_mate_against_white(stockfish):
    fen = after_moves("f2f3", "e7e5")
    result = analyze_position(fen, "g2g4")
    assert result["perspective"] == "white"
    assert result["depth"] == 8
    assert result["played_line"] == {
        "pv_uci": ["g2g4", "d8h4"],
        "score": {"unit": "mate", "value": -1},
    }
    assert result["best_line"]["score"]["unit"] == "cp"
    board = chess.Board(fen)
    for uci in result["best_line"]["pv_uci"]:
        board.push_uci(uci)


def test_black_mate_is_positive_and_identical_lines_agree(stockfish):
    result = analyze_position(after_moves("f2f3", "e7e5", "g2g4"), "d8h4")
    assert result["perspective"] == "black"
    assert (
        result["best_line"]
        == result["played_line"]
        == {
            "pv_uci": ["d8h4"],
            "score": {"unit": "mate", "value": 1},
        }
    )


def test_omitting_played_move_keeps_only_recommendation(stockfish):
    result = analyze_position(chess.STARTING_FEN)
    assert result["played_line"] is None
    assert result["best_line"]["pv_uci"]


@pytest.mark.parametrize(
    "fen",
    [
        after_moves("f2f3", "e7e5", "g2g4", "d8h4"),
        "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1",
    ],
)
def test_can_preview_but_cannot_analyze_mate_and_stalemate(fen):
    assert preview_position(fen)["legal_moves"] == []
    with pytest.raises(AppError) as error:
        analyze_position(fen)
    assert error.value.code == "NO_LEGAL_MOVES"


def test_missing_engine_reports_error_without_exposing_path(monkeypatch, tmp_path):
    monkeypatch.setenv("STOCKFISH_PATH", str(tmp_path / "missing"))
    with pytest.raises(AppError) as error:
        analyze_position(chess.STARTING_FEN)
    assert error.value.code == "ENGINE_UNAVAILABLE"
    assert str(tmp_path) not in error.value.message


def test_timeout_returns_a_tool_error(monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", timeout)
    with pytest.raises(AppError) as error:
        analyze_position(chess.STARTING_FEN)
    assert error.value.code == "TOOL_TIMEOUT"
