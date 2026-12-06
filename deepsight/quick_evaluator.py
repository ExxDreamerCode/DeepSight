from __future__ import annotations

import threading
import time

import chess
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .engine_manager import EngineManager, EngineProtocol
from .models.game_state import MoveEval


class QuickEvaluator(QObject):
    eval_ready = pyqtSignal(object, object, object, str)
    engine_output = pyqtSignal(str)

    def __init__(
        self,
        engine_path: str = "",
        protocol: EngineProtocol = EngineProtocol.UCI,
        movetime_ms: int = 7000,
    ):
        super().__init__()
        self._engine_path = engine_path
        self._protocol = protocol
        self._movetime_ms = movetime_ms

        self._engine: EngineManager | None = None
        self._running = False
        self._timer: QTimer | None = None
        self._start_time = 0.0
        self._board_turn = chess.WHITE
        self._fen: str | None = None

        self._generation = 0
        self._running_generation = 0

        self._last_pv: chess.Move | None = None
        self._last_score_cp: float | None = None
        self._last_mate: int | None = None
        self._last_depth: int = 0
        self._awaiting_stop = False
        self._pending_fen: str | None = None
        self._pending_gen = 0
        self._pending_board: chess.Board | None = None
        self._infinite = False
        self._discard_polls: int = 0
        self._start_done = threading.Event()
        self._start_ok = False
        self._start_managed = False

    def ensure_started(self) -> bool:
        if self._engine is not None and self._engine._ready:
            return True
        if self._engine is not None:
            if not self._start_done.is_set():
                return False
            if not self._start_ok:
                return False
        self._engine = EngineManager(self._engine_path, self._protocol)
        self._start_done.clear()
        self._start_ok = False
        self._start_managed = True
        threading.Thread(target=self._start_engine_thread, daemon=True).start()
        return False

    def _start_engine_thread(self) -> None:
        try:
            self._start_ok = self._engine.start()
        finally:
            self._start_done.set()

    def _launch_search(self, board: chess.Board, gen: int, infinite: bool = False):
        if not self.ensure_started():
            return
        self._engine.set_position(board)
        self._engine.get_output()
        if infinite:
            self._engine.start_analysis(infinite=True)
        else:
            self._engine.start_analysis(movetime=self._movetime_ms)
        self._board_turn = board.turn
        self._discard_polls = 1 if (self._fen is not None and self._fen != board.fen()) else 0
        self._fen = board.fen()
        self._running_generation = gen
        self._running = True
        self._awaiting_stop = False
        self._infinite = infinite
        self._start_time = time.time()

    def _ensure_poll_timer(self) -> None:
        if self._timer is None:
            self._timer = QTimer()
            self._timer.timeout.connect(self._poll)
        self._timer.start(50)

    def evaluate(self, board: chess.Board):
        ready = self._engine is not None and self._engine._ready
        if not ready:
            if not self.ensure_started():
                if self._engine is not None and not self._start_done.is_set():
                    self._pending_board = board
                    self._pending_fen = board.fen()
                    self._pending_gen = self._generation + 1
                    self._ensure_poll_timer()
                return

        self._generation += 1
        current_gen = self._generation

        board_changed = self._fen is not None and self._fen != board.fen()
        if board_changed:
            self._last_pv = None
            self._last_score_cp = None
            self._last_mate = None
            self._last_depth = 0

        if self._running:
            if not self._awaiting_stop and not self._infinite:
                self._awaiting_stop = True
                self._engine.stop_analysis()
                self._engine.get_output()
            if self._infinite:
                self._engine.stop_analysis()
                self._engine.get_output()
                self._launch_search(board, current_gen, infinite=True)
            else:
                self._pending_board = board
                self._pending_fen = board.fen()
                self._pending_gen = current_gen
                if self._timer is None:
                    self._timer = QTimer()
                    self._timer.timeout.connect(self._poll)
                    self._timer.start(50)
            return

        if self._timer:
            self._timer.stop()

        self._launch_search(board, current_gen)

        if self._timer is None:
            self._timer = QTimer()
            self._timer.timeout.connect(self._poll)
        self._timer.start(50)

    def evaluate_infinite(self, board: chess.Board):
        ready = self._engine is not None and self._engine._ready
        if not ready:
            if not self.ensure_started():
                if self._engine is not None and not self._start_done.is_set():
                    self._pending_board = board
                    self._pending_fen = board.fen()
                    self._pending_gen = self._generation + 1
                    self._ensure_poll_timer()
                return

        self._generation += 1
        current_gen = self._generation

        if self._running:
            self._engine.stop_analysis()
            self._engine.get_output()

        self._launch_search(board, current_gen, infinite=True)

        if self._timer is None:
            self._timer = QTimer()
            self._timer.timeout.connect(self._poll)
        self._timer.start(50)

    def _poll(self):
        if self._engine is None:
            self._stop()
            return

        if self._start_managed and not self._start_done.is_set():
            return

        if self._start_managed and not self._engine._ready:
            self._stop()
            return

        if not self._running and self._pending_board is not None:
            board = self._pending_board
            gen = self._pending_gen
            self._pending_board = None
            self._pending_fen = None
            self._pending_gen = 0
            self._generation = gen
            self._launch_search(board, gen, infinite=self._infinite)
            return

        lines = self._engine.get_output()

        if self._discard_polls > 0:
            self._discard_polls -= 1
            lines = [line for line in lines if "score mate" in line or "score cp 0" in line]

        if self._awaiting_stop:
            bestmove_found = False
            for line in lines:
                if line.startswith("bestmove"):
                    bestmove_found = True
                    break
            if bestmove_found and self._pending_board is not None:
                self._launch_search(self._pending_board, self._pending_gen)
                self._pending_board = None
                self._pending_fen = None
                self._pending_gen = 0
            elif bestmove_found:
                self._stop()
                return
            else:
                return

        if not self._running or self._engine is None:
            self._stop()
            return

        my_gen = self._running_generation
        if my_gen != self._generation:
            self._stop()
            return

        timeout = not self._infinite and (
            time.time() - self._start_time > self._movetime_ms / 1000.0 + 0.5
        )

        for line in lines:
            self.engine_output.emit(line)
            if self._generation != my_gen:
                self._stop()
                return

            if line.startswith("bestmove"):
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        bm = chess.Move.from_uci(parts[1])
                        self._last_pv = bm
                    except Exception:
                        pass
                self._emit_final()
                if self._infinite:
                    if self._engine and self._fen is not None:
                        try:
                            board = chess.Board(self._fen)
                            self._engine.stop_analysis()
                            self._engine.get_output()
                            self._launch_search(board, self._generation, infinite=True)
                        except Exception:
                            self._stop()
                    return
                else:
                    self._stop()
                    return

            info = self._engine.parse_uci_info(line)
            if info is None:
                continue

            score_cp = info.get("score_cp")
            mate = info.get("mate")
            depth = info.get("depth", 0)

            if score_cp is not None or mate is not None:
                if score_cp is not None:
                    self._last_score_cp = float(score_cp)
                self._last_mate = mate
                self._last_depth = depth

                if "pv" in info:
                    try:
                        pv_strs = info["pv"].split()
                        if pv_strs:
                            self._last_pv = chess.Move.from_uci(pv_strs[0])
                    except Exception:
                        pass

                pv_to_emit = self._last_pv
                ev = MoveEval(
                    move=pv_to_emit or chess.Move.null(),
                    score_cp=float(score_cp) if score_cp is not None else None,
                    mate=mate,
                    depth=depth,
                )

                turn = self._board_turn
                fen = self._fen
                self.eval_ready.emit(ev, pv_to_emit, turn, fen)

        if timeout:
            self._emit_final()
            self._stop()

    def _emit_final(self):
        if self._last_score_cp is not None or self._last_mate is not None:
            pv_to_emit = self._last_pv
            ev = MoveEval(
                move=pv_to_emit or chess.Move.null(),
                score_cp=self._last_score_cp,
                mate=self._last_mate,
                depth=self._last_depth,
            )
            turn = self._board_turn
            fen = self._fen
            self.eval_ready.emit(ev, pv_to_emit, turn, fen)

    def _finish(self):
        self._running = False
        self._awaiting_stop = False
        self._fen = None
        self._pending_board = None
        self._pending_fen = None
        self._pending_gen = 0
        if self._timer:
            self._timer.stop()
        try:
            if self._engine:
                self._engine.stop_analysis()
                self._engine.get_output()
        except Exception:
            pass

    def _stop(self):
        self._running = False
        self._awaiting_stop = False
        self._infinite = False
        self._fen = None
        self._pending_board = None
        self._pending_fen = None
        self._pending_gen = 0
        if self._timer:
            self._timer.stop()
        try:
            if self._engine:
                self._engine.stop_analysis()
                self._engine.get_output()
        except Exception:
            pass

    def stop(self):
        self._stop()
        if self._engine:
            self._engine.stop()
            self._engine = None

    def is_stale(self, board: chess.Board) -> bool:
        return self._fen is not None and self._fen != board.fen()

    def update_settings(self, engine_path: str, protocol: EngineProtocol, movetime_ms: int):
        needs_restart = engine_path != self._engine_path or protocol != self._protocol
        self._engine_path = engine_path
        self._protocol = protocol
        self._movetime_ms = movetime_ms
        if needs_restart:
            self.stop()

    def stop_analysis_only(self):
        self._running = False
        self._awaiting_stop = False
        self._infinite = False
        self._pending_board = None
        self._pending_fen = None
        self._pending_gen = 0
        if self._timer:
            self._timer.stop()
        if self._engine:
            try:
                self._engine.stop_analysis()
                self._engine.get_output()
            except Exception:
                pass
        self._fen = None
