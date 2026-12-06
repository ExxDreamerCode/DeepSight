from __future__ import annotations

from deepsight.models.game_state import STARTING_FEN, GameState

CHESS960_FEN = "rnqbrkbn/pppppppp/8/8/8/8/PPPPPPPP/RNQBRKBN w KQkq - 0 1"

PGN960 = f"""[Event "Chess960"]
[Variant "Fischerandom"]
[FEN "{CHESS960_FEN}"]

1. e4 e5 *
"""

PGN_STANDARD = """[Event "Standard"]
[Result "*"]

1. e4 e5 *
"""


def _castling_field(fen: str) -> str:
    return fen.split(" ")[2]


def test_chess960_pgn_preserves_castling_rights():
    state = GameState()
    assert state.load_pgn(PGN960)

    assert state.chess960 is True
    assert state.board.chess960 is True

    assert _castling_field(state.board.fen()) != "-"
    assert state.board.fen() != STARTING_FEN


def test_chess960_get_position_at_preserves_castling():
    state = GameState()
    assert state.load_pgn(PGN960)

    start_board = state.get_position_at(-1)
    assert start_board.chess960 is True
    assert _castling_field(start_board.fen()) != "-"


def test_standard_pgn_stays_standard():
    state = GameState()
    assert state.load_pgn(PGN_STANDARD)

    assert state.chess960 is False
    assert state.board.chess960 is False
    assert state.board.fen() == STARTING_FEN


def test_load_fen_chess960_preserves_castling():
    state = GameState()
    assert state.load_fen(CHESS960_FEN)

    assert state.chess960 is True
    assert state.board.chess960 is True
    assert _castling_field(state.board.fen()) != "-"
    assert state._initial_fen == CHESS960_FEN


def test_load_fen_standard_stays_standard():
    state = GameState()
    assert state.load_fen(STARTING_FEN)

    assert state.chess960 is False
    assert state.board.chess960 is False
    assert state.board.fen() == STARTING_FEN
