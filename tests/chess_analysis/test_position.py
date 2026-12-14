import chess
import pytest

from src.chess_analysis import preview_position, validate_position
from src.errors import AppError


@pytest.mark.parametrize(
    "fen",
    [
        None,
        5,
        "",
        chess.STARTING_BOARD_FEN,
        "not a complete FEN with fields",
        "8/8/8/8/8/8/8/8 w - - 0 1",
        "8/8/8/8/8/8/4k3/4K3 w - - 0 1",
        "4k3/8/8/8/8/8/8/4K3 w K - 0 1",
        "4k3/8/8/8/8/8/8/4K3 w - a6 0 1",
        chess.STARTING_FEN[:-1] + "0",
    ],
)
def test_rejects_incomplete_or_impossible_positions(fen):
    with pytest.raises(AppError) as error:
        validate_position(fen)
    assert error.value.code == "INVALID_FEN"
    assert error.value.field == "fen"


@pytest.mark.parametrize("move", [False, "", "e4", "e2e5", "e7e5", "0000", "e2e4q"])
def test_rejects_invalid_or_illegal_moves(move):
    with pytest.raises(AppError) as error:
        validate_position(chess.STARTING_FEN, move)
    assert error.value.code == "ILLEGAL_MOVE"
    assert error.value.field == "played_move_uci"


def test_preview_keeps_original_moves_and_separates_after_fen():
    assert validate_position(chess.STARTING_FEN) is None
    initial = preview_position(chess.STARTING_FEN)
    assert "after_fen" not in initial
    assert len(initial["legal_moves"]) == 20
    preview = preview_position(chess.STARTING_FEN, "e2e4")
    assert (
        preview.pop("after_fen")
        == "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"
    )
    assert preview == initial
    assert "e2e4" in initial["legal_moves"]


@pytest.mark.parametrize(
    ("fen", "move", "after"),
    [
        ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1", "4k3/8/8/8/8/8/8/5RK1 b - - 1 1"),
        ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8n", "N3k3/8/8/8/8/8/8/4K3 b - - 0 1"),
        (
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2",
            "e5d6",
            "4k3/8/3P4/8/8/8/8/4K3 b - - 0 2",
        ),
    ],
)
def test_previews_special_moves(fen, move, after):
    preview = preview_position(fen, move)
    assert move in preview["legal_moves"]
    assert preview["after_fen"] == after
