from __future__ import annotations

from deepsight.models.game_state import GameState

PGN = """
[Event "Short"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *
"""


def _load() -> GameState:
    state = GameState()
    assert state.load_pgn(PGN)
    return state


def test_content_version_increments_on_load_pgn():
    state = GameState()
    before = state._content_version
    assert state.load_pgn(PGN)
    assert state._content_version > before


def test_content_version_increments_on_make_move():
    state = _load()
    state.go_to_end()
    before = state._content_version
    move = next(iter(state.board.legal_moves))
    assert state.make_move(move) is not None
    assert state._content_version > before


def test_content_version_increments_on_clear():
    state = _load()
    before = state._content_version
    state.clear()
    assert state._content_version > before


def test_get_position_at_returns_copy():
    state = _load()
    state.go_to_end()
    idx = state.current_move_index
    board1 = state.get_position_at(idx)
    board1.push(next(iter(board1.legal_moves)))
    board2 = state.get_position_at(idx)
    assert board1 != board2


def test_get_position_at_cached_boards_are_equal():
    state = _load()
    state.go_to_end()
    idx = state.current_move_index
    board1 = state.get_position_at(idx)
    board2 = state.get_position_at(idx)
    assert board1 is not board2
    assert board1.fen() == board2.fen()


def test_cache_cleared_on_make_move():
    state = _load()
    state.go_to_end()
    idx = state.current_move_index
    state.get_position_at(idx)
    assert len(state._position_cache) > 0
    move = next(iter(state.board.legal_moves))
    state.make_move(move)
    assert len(state._position_cache) == 0


def test_cache_cleared_on_clear():
    state = _load()
    state.go_to_end()
    state.get_position_at(state.current_move_index)
    assert len(state._position_cache) > 0
    state.clear()
    assert len(state._position_cache) == 0
