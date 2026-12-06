import io
from dataclasses import dataclass, field

import chess
import chess.pgn

STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


@dataclass
class MoveEval:
    move: chess.Move
    score_cp: float | None = None
    mate: int | None = None
    depth: int | None = None
    best_line: list[chess.Move] = field(default_factory=list)
    multipv: int = 1

    @property
    def score(self) -> str | None:
        if self.mate is not None:
            return f"#{self.mate}"
        if self.score_cp is not None:
            return f"{self.score_cp / 100.0:+.2f}"
        return None

    @property
    def score_num(self) -> float | None:
        if self.mate is not None:
            if self.mate == 0:
                return None
            sign = 1 if self.mate > 0 else -1
            return sign * 10000.0 / abs(self.mate)
        return self.score_cp / 100.0 if self.score_cp is not None else None


@dataclass
class AnalyzedMove:
    move_number: int
    move: chess.Move
    san: str
    player: chess.Color

    eval_before: MoveEval | None = None
    eval_after: MoveEval | None = None
    best_move: chess.Move | None = None

    classification: str = ""

    depth: int = 0

    is_book: bool = False

    classification_reason: str = ""
    ep_loss: float | None = None
    see: int | None = None
    is_sacrifice: bool = False
    alternatives: list[MoveEval] = field(default_factory=list)

    analysis_signature: str | None = None

    def has_analysis(self) -> bool:
        return self.classification not in ("", "Unknown")

    def is_analyzed_for(self, signature: str) -> bool:
        return self.has_analysis() and self.analysis_signature == signature


@dataclass
class VariantBranch:
    fork_index: int
    moves: list[AnalyzedMove]


class GameState:
    def __init__(self):
        self.board = chess.Board()
        self.moves: list[AnalyzedMove] = []
        self.branches: list[VariantBranch] = []
        self.headers: dict[str, str] = {}
        self.current_move_index: int = -1
        self.pgn_string: str = ""
        self._initial_fen: str = STARTING_FEN
        self.chess960: bool = False
        self._content_version: int = 0
        self._position_cache: dict[int, chess.Board] = {}

    def clear(self):
        self._initial_fen = STARTING_FEN
        self.chess960 = False
        self.board = self._new_board()
        self.moves.clear()
        self.branches.clear()
        self.headers.clear()
        self.current_move_index = -1
        self.pgn_string = ""
        self._content_version += 1
        self._position_cache.clear()

    def load_pgn(self, pgn_text: str) -> bool:
        try:
            self.clear()

            lines = []
            for line in pgn_text.strip().split("\n"):
                line = line.strip()
                if line:
                    lines.append(line)
            clean_text = "\n".join(lines)

            pgn_io = io.StringIO(clean_text)
            game = chess.pgn.read_game(pgn_io)

            if game is None:
                pgn_io.seek(0)
                games = []
                while True:
                    g = chess.pgn.read_game(pgn_io)
                    if g is None:
                        break
                    games.append(g)

                if not games:
                    return False
                game = games[0]

            self.pgn_string = pgn_text
            self.headers = dict(game.headers.items())

            initial_fen = game.headers.get("FEN", STARTING_FEN)
            self._initial_fen = initial_fen

            self.chess960 = bool(game.headers) and game.headers.is_chess960()
            self.board = self._new_board()
            if initial_fen != STARTING_FEN:
                self.board.set_fen(initial_fen)
            node = game
            move_number = 1

            while node.variations:
                node = node.variations[0]
                move = node.move
                player = self.board.turn

                try:
                    san = self.board.san(move)
                except Exception:
                    san = move.uci()

                analyzed = AnalyzedMove(move_number=move_number, move=move, san=san, player=player)
                self.moves.append(analyzed)
                self.board.push(move)

                if player == chess.BLACK:
                    move_number += 1

            self.board = self.get_position_at(-1)
            self.current_move_index = -1
            self._content_version += 1

            return True

        except Exception as e:
            print(f"PGN parsing error: {e}")
            return False

    def load_fen(self, fen: str) -> bool:
        self.clear()
        try:
            probe = chess.Board(chess960=True)
            try:
                probe.set_fen(fen)
                self.chess960 = probe.has_chess960_castling_rights()
            except Exception:
                self.chess960 = False

            self.board = self._new_board()
            self.board.set_fen(fen)
            self._initial_fen = fen
            self.current_move_index = -1
            return True
        except Exception as e:
            print(f"FEN parsing error: {e}")
            return False

    def _new_board(self) -> chess.Board:
        return chess.Board(chess960=self.chess960)

    def get_position_at(self, move_index: int) -> chess.Board:
        if move_index < 0 or not self.moves:
            return self._board_at(-1)

        cached = self._position_cache.get(move_index)
        if cached is not None:
            return cached.copy()

        base_index = -1
        board = self._board_at(-1)
        for cached_index in sorted(self._position_cache):
            if -1 <= cached_index < move_index:
                base_index = cached_index
                board = self._position_cache[cached_index].copy()

        for i in range(base_index + 1, move_index + 1):
            if i < len(self.moves):
                board.push(self.moves[i].move)

        self._position_cache[move_index] = board.copy()
        if len(self._position_cache) > 512:
            self._position_cache.clear()
        return self._position_cache[move_index].copy()

    def _board_at(self, move_index: int) -> chess.Board:
        board = self._new_board()
        board.set_fen(self._initial_fen)
        if move_index < 0 or not self.moves:
            return board
        for i in range(move_index + 1):
            if i < len(self.moves):
                board.push(self.moves[i].move)
        return board

    def go_to_move(self, move_index: int):
        if move_index < -1 or move_index >= len(self.moves):
            return
        self.current_move_index = move_index
        self.board = self.get_position_at(move_index)

    def go_forward(self):
        if self.current_move_index < len(self.moves) - 1:
            self.go_to_move(self.current_move_index + 1)

    def go_back(self):
        if self.current_move_index > -1:
            self.go_to_move(self.current_move_index - 1)
        else:
            self.go_to_move(-1)

    def go_to_start(self):
        self.go_to_move(-1)

    def go_to_end(self):
        if self.moves:
            self.go_to_move(len(self.moves) - 1)
        else:
            self.go_to_move(-1)

    def can_go_forward(self) -> bool:
        return self.current_move_index < len(self.moves) - 1

    def can_go_back(self) -> bool:
        return self.current_move_index > -1

    @property
    def current_move(self) -> AnalyzedMove | None:
        if 0 <= self.current_move_index < len(self.moves):
            return self.moves[self.current_move_index]
        return None

    def get_branches_for_index(self, move_index: int) -> list[VariantBranch]:
        return [b for b in self.branches if b.fork_index == move_index]

    def make_move(self, move: chess.Move) -> AnalyzedMove | None:
        if not self.board.is_legal(move):
            return None

        idx = self.current_move_index

        for br in self.branches:
            if br.fork_index == idx and br.moves and br.moves[0].move == move:
                self.activate_branch(br)
                return br.moves[0]

        if idx < len(self.moves) - 1:
            tail = self.moves[idx + 1 :]
            if tail and not any(
                b.fork_index == idx and b.moves and b.moves[0].move == tail[0].move
                for b in self.branches
            ):
                self.branches.append(VariantBranch(fork_index=idx, moves=list(tail)))
            del self.moves[idx + 1 :]

        self._content_version += 1
        self._position_cache.clear()

        player = self.board.turn
        try:
            san = self.board.san(move)
        except Exception:
            san = move.uci()

        am = AnalyzedMove(move_number=len(self.moves) + 1, move=move, san=san, player=player)

        self.moves.append(am)
        self.board.push(move)
        self.current_move_index = len(self.moves) - 1
        return am

    def activate_branch(self, branch: VariantBranch):
        idx = branch.fork_index
        self.moves = self.moves[: idx + 1] + list(branch.moves)
        self._content_version += 1
        self._position_cache.clear()
        try:
            self.branches.remove(branch)
        except ValueError:
            pass

        self.go_to_move(len(self.moves) - 1)
