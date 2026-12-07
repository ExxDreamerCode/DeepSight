import os
import threading
import time

import chess
from PyQt6.QtCore import QMutex, QMutexLocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeyEvent
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .analysis_engine import AnalysisEngine
from .board_widget import BoardWidget
from .engine_registry import get_data_path
from .eval_bar import EvalBar
from .input_panel import InputPanel
from .models.game_state import GameState, MoveEval
from .move_classifier import BookChecker, MoveClassifier
from .move_list_panel import MoveListPanel
from .quick_evaluator import QuickEvaluator
from .sound_manager import SoundManager


class EngineOutputDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Engine Output")
        self.setMinimumSize(600, 400)
        layout = QVBoxLayout(self)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setStyleSheet("background: #1a1a1a; color: #0f0; font-family: monospace;")
        layout.addWidget(self.text)
        btn = QPushButton("Clear")
        btn.clicked.connect(self.text.clear)
        layout.addWidget(btn)

    def append(self, text: str):
        self.text.append(text)
        sb = self.text.verticalScrollBar()
        sb.setValue(sb.maximum())


class MainWindow(QMainWindow):
    _debug_log_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("DeepSight - Chess Analyzer")
        self.setMinimumSize(1100, 700)

        icon_path = get_data_path("images/logo/logo_outline.PNG")
        if os.path.isfile(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.game_state = GameState()
        self.book_checker = BookChecker("books")
        self.classifier = MoveClassifier(self.book_checker)
        book_count = self.book_checker.load_books()
        print(f"Loaded {book_count} book moves")

        self.analysis: AnalysisEngine | None = None
        self._skip_live = False
        self._debug_dialog = EngineOutputDialog(self)
        self._debug_log_signal.connect(
            self._debug_dialog.append, Qt.ConnectionType.QueuedConnection
        )
        self.quick_eval: QuickEvaluator | None = None
        self._last_live_eval: MoveEval | None = None
        self._last_live_best_move: chess.Move | None = None
        self._last_live_fen: str | None = None
        self._eval_mutex = QMutex()
        self._quick_eval_pending = False
        self._quick_eval_timer: QTimer | None = None
        self._last_ui_paint: float = 0.0
        self.sound_manager = SoundManager()

        self._setup_ui()
        self._setup_menu()
        self._connect_signals()

        QTimer.singleShot(500, self._quick_evaluate)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_label = QLabel("Ready")
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(200)
        self.progress_bar.setVisible(False)
        self.status_bar.addWidget(self.status_label)
        self.status_bar.addPermanentWidget(self.progress_bar)

        self.book_indicator = QLabel("")
        self.book_indicator.setStyleSheet("color: #888; font-style: italic;")
        self.status_bar.addPermanentWidget(self.book_indicator)

        self.setStyleSheet("""
            QMainWindow { background-color: #1a1a1a; }
            QStatusBar { background: #222; color: #aaa; }
            QMenuBar { background: #222; color: #ccc; }
            QMenuBar::item:selected { background: #444; }
            QMenu { background: #2a2a2a; color: #ccc; border: 1px solid #555; }
            QMenu::item:selected { background: #4a4a4a; }
        """)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        self.input_panel = InputPanel(self.game_state, self.sound_manager)
        self.input_panel.setFixedWidth(312)
        main_layout.addWidget(self.input_panel)

        center = QWidget()
        cl = QHBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)

        self.board = BoardWidget(self.game_state)
        cl.addWidget(self.board, 1)

        self.eval_bar = EvalBar()
        cl.addWidget(self.eval_bar)

        main_layout.addWidget(center, 1)

        self.move_list = MoveListPanel(self.game_state)
        self.move_list.setMinimumWidth(280)
        main_layout.addWidget(self.move_list)

    def _setup_menu(self):
        mb = self.menuBar()
        fm = mb.addMenu("File")
        a = QAction("Load PGN...", self)
        a.triggered.connect(lambda: self._ui_click_and(self._menu_load_pgn))
        fm.addAction(a)
        fm.addSeparator()
        a = QAction("Exit", self)
        a.triggered.connect(lambda: self._ui_click_and(self.close))
        fm.addAction(a)

        vm = mb.addMenu("View")
        a = QAction("Flip Board", self)
        a.triggered.connect(lambda: self._ui_click_and(self.board.flip_board))
        vm.addAction(a)

        a = QAction("Sound", self)
        a.setCheckable(True)
        a.setChecked(self.sound_manager.is_enabled())
        a.triggered.connect(
            lambda checked: self._ui_click_and(lambda: self.sound_manager.set_enabled(checked))
        )
        vm.addAction(a)
        vm.addSeparator()

        dm = mb.addMenu("Debug")
        a = QAction("Show Engine Output", self)
        a.triggered.connect(lambda: self._ui_click_and(self._debug_dialog.show))
        dm.addAction(a)
        a = QAction("Test Engine Direct", self)
        a.triggered.connect(lambda: self._ui_click_and(self._test_engine_direct))
        dm.addAction(a)

        am = mb.addMenu("Analysis")
        a = QAction("Start Analysis", self)
        a.triggered.connect(lambda: self._ui_click_and(lambda: self._start_analysis("start")))
        am.addAction(a)
        a = QAction("Stop", self)
        a.triggered.connect(lambda: self._ui_click_and(self._stop_analysis))
        am.addAction(a)

        hm = mb.addMenu("Help")
        a = QAction("About DeepSight", self)
        a.triggered.connect(self._show_about)
        hm.addAction(a)

    def _show_about(self):
        from deepsight.self_check import build_report

        report = build_report(handshake=False)
        engines = "<br>".join(
            f"{name.capitalize()} {engine['version']} - "
            f"{'found' if engine['present'] else 'not found'}"
            for name, engine in report["engines"].items()
        )
        QMessageBox.about(
            self,
            "About DeepSight",
            f"<b>DeepSight {report['version']}</b><br><br>"
            f"Chess analysis with the engines built in.<br><br>"
            f"{engines}<br><br>"
            f"Python {report['python']}, Qt {report['qt']}<br>"
            f"{report['platform']} {report['machine']}",
        )

    def _connect_signals(self):
        self.input_panel.pgn_loaded.connect(self._on_pgn_loaded)
        self.input_panel.fen_loaded.connect(self._on_fen_loaded)
        self.input_panel.analysis_started.connect(self._start_analysis)
        self.input_panel.analysis_stopped.connect(self._stop_analysis)
        self.input_panel.move_input.connect(self._on_manual_move)
        self.input_panel.clear_requested.connect(self._on_clear)
        self.board.move_made.connect(self._on_board_move)
        self.move_list.move_selected.connect(self._on_move_selected)
        self.move_list.navigation_requested.connect(self._on_navigation_requested)
        self.move_list.branch_activated.connect(self._on_branch_activated)
        self.input_panel.analysis_stopped.connect(self._stop_quick_eval)
        self.input_panel.engine_changed.connect(self._quick_evaluate)

    def _on_navigation_requested(self, direction: str):
        if direction == "forward":
            self.game_state.go_forward()
        elif direction == "back":
            self.game_state.go_back()
        elif direction == "start":
            self.game_state.go_to_start()
        elif direction == "end":
            self.game_state.go_to_end()
        else:
            return

        self._update_display_after_navigation(scroll_history=True)

    def _update_display_after_navigation(self, scroll_history: bool = False):
        cur = self.game_state.current_move
        idx = self.game_state.current_move_index

        self.board.update()
        self.move_list.select_move(idx, scroll=scroll_history)

        self._quick_evaluate()

        if cur:
            self.board.set_last_move(cur.move)
            classification = cur.classification or None
            self.board.set_move_classification(cur.move.to_square, classification)
            if cur.best_move:
                self.board.set_best_move_arrow(cur.best_move.from_square, cur.best_move.to_square)
            else:
                self.board.clear_arrow()

            if idx == 0:
                board_before = self.game_state.get_position_at(-1)
            else:
                board_before = self.game_state.get_position_at(idx - 1)

            is_capture = board_before.is_capture(cur.move)
            is_castle = board_before.is_castling(cur.move)

            board_before.push(cur.move)
            is_checkmate = board_before.is_checkmate()
            is_check = board_before.is_check()
            board_before.pop()

            self.sound_manager.play_move(
                capture=is_capture,
                check=is_check,
                checkmate=is_checkmate,
                castle=is_castle,
            )

            ev_after = cur.eval_after
            ev_before_next = None
            if idx + 1 < len(self.game_state.moves):
                ev_before_next = self.game_state.moves[idx + 1].eval_before

            if ev_after:
                board_after = self.game_state.get_position_at(idx)
                turn_after = board_after.turn
                score_cp = ev_after.score_cp
                mate = ev_after.mate
                if turn_after == chess.BLACK:
                    if score_cp is not None:
                        score_cp = -score_cp
                    if mate is not None:
                        mate = -mate
                self.eval_bar.set_eval(score_cp=score_cp, mate=mate, depth=ev_after.depth or 0)
            elif ev_before_next:
                next_move = self.game_state.moves[idx + 1]
                score_cp = ev_before_next.score_cp
                mate = ev_before_next.mate
                if next_move.player == chess.BLACK:
                    if score_cp is not None:
                        score_cp = -score_cp
                    if mate is not None:
                        mate = -mate
                self.eval_bar.set_eval(
                    score_cp=score_cp, mate=mate, depth=ev_before_next.depth or 0
                )
            elif cur.eval_before:
                ev = cur.eval_before
                score_cp = ev.score_cp
                mate = ev.mate
                if cur.player == chess.BLACK:
                    if score_cp is not None:
                        score_cp = -score_cp
                    if mate is not None:
                        mate = -mate
                self.eval_bar.set_eval(score_cp=score_cp, mate=mate, depth=ev.depth or 0)
            else:
                board = self.game_state.get_position_at(idx)
                if board.is_checkmate():
                    if board.turn == chess.WHITE:
                        self.eval_bar.set_eval(mate=-1, depth=0)
                    else:
                        self.eval_bar.set_eval(mate=1, depth=0)
                elif (
                    board.is_stalemate()
                    or board.is_insufficient_material()
                    or board.can_claim_draw()
                ):
                    self.eval_bar.set_eval(score_cp=0.0, depth=0)
                else:
                    pass

            if cur.eval_before or cur.eval_after:
                if cur.classification:
                    self.status_label.setText(
                        f"Move {cur.move_number}: {cur.san} — {cur.classification}"
                    )
                else:
                    self.status_label.setText(f"Move {cur.move_number}: {cur.san}")
            else:
                self.status_label.setText(f"Move {cur.move_number}: {cur.san}")
        else:
            self.board.clear_arrow()
            self.board.set_last_move(None)
            self.board.set_move_classification(None, None)
            self.eval_bar.clear()
            self.status_label.setText("Start position")

    def _ui_click_and(self, func):
        self.sound_manager.play_ui_click()
        func()

    def _ready_to_paint(self) -> bool:
        now = time.monotonic()
        if now - self._last_ui_paint < 0.1:
            return False
        self._last_ui_paint = now
        return True

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Left:
            self._on_navigation_requested("back")
            event.accept()
        elif event.key() == Qt.Key.Key_Right:
            self._on_navigation_requested("forward")
            event.accept()
        elif event.key() == Qt.Key.Key_Home:
            self._on_navigation_requested("start")
            event.accept()
        elif event.key() == Qt.Key.Key_End:
            self._on_navigation_requested("end")
            event.accept()
        else:
            super().keyPressEvent(event)

    def _debug(self, text: str):
        self._debug_dialog.append(text)

    def _test_engine_direct(self):
        ep = self.input_panel.get_engine_path()
        pr = self.input_panel.get_protocol()
        if not ep:
            self._debug("No engine path available")
            return
        self._debug(f"Testing engine: {ep} ({pr.value})")
        thread = threading.Thread(target=self._test_engine_worker, args=(ep, pr), daemon=True)
        thread.start()

    def _debug_log(self, text: str):
        self._debug_log_signal.emit(text)

    def _test_engine_worker(self, ep: str, pr) -> None:
        from .engine_manager import EngineManager

        eng = EngineManager(ep, pr)
        ok = eng.start()
        self._debug_log(f"Engine start: {ok}")
        if not ok:
            return
        self._debug_log(f"Engine reports: {eng.name}")
        eng.set_position_from_moves([])
        eng.start_analysis(movetime=2000)
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            lines = eng.get_output()
            for line in lines:
                self._debug_log(f"  {line}")
                if line.startswith("bestmove"):
                    break
            if lines and lines[-1].startswith("bestmove"):
                break
            time.sleep(0.05)
        eng.stop_analysis()
        eng.stop()
        lines = eng.get_output()
        self._debug_log(f"Engine output ({len(lines)} lines):")
        for line in lines:
            self._debug_log(f"  {line}")

    def _on_pgn_loaded(self, text: str):
        self._stop_analysis()
        self._stop_quick_eval(hard=True)
        if self.game_state.load_pgn(text):
            self.board.update()
            self.board.set_move_classification(None, None)
            self.eval_bar.clear()
            self.move_list.refresh()
            full_moves = self.game_state.moves[-1].move_number if self.game_state.moves else 0
            self.status_label.setText(f"Loaded PGN: {full_moves} moves")
            self._quick_evaluate()
        else:
            QMessageBox.warning(self, "Error", "Failed to parse PGN")

    def _on_fen_loaded(self, fen: str):
        self._stop_analysis()
        self._stop_quick_eval(hard=True)
        if self.game_state.load_fen(fen):
            self.board.update()
            self.board.set_move_classification(None, None)
            self.eval_bar.clear()
            self.move_list.refresh()
            self.status_label.setText("Loaded FEN position")
            self._quick_evaluate()
        else:
            QMessageBox.warning(self, "Error", "Invalid FEN")

    def _make_move(self, move: chess.Move):
        if not self.game_state.board.is_legal(move):
            return

        board = self.game_state.board
        is_capture = board.is_capture(move)
        is_castle = board.is_castling(move)

        board.push(move)
        is_checkmate = board.is_checkmate()
        is_check = board.is_check()
        board.pop()

        with QMutexLocker(self._eval_mutex):
            self._quick_eval_pending = False
            if self._quick_eval_timer:
                self._quick_eval_timer.stop()
                self._quick_eval_timer = None

        self._stop_quick_eval()

        am = self.game_state.make_move(move)
        if am is None:
            return

        self.board.set_move_classification(None, None)
        self.board.set_last_move(move)
        self.board.clear_arrow()
        self.move_list.refresh(select_index=self.game_state.current_move_index, scroll=False)
        self._skip_live = True

        self.sound_manager.play_move(
            capture=is_capture,
            check=is_check,
            checkmate=is_checkmate,
            castle=is_castle,
        )

        self.status_label.setText(f"Move {len(self.game_state.moves)}: {am.san}")

        self._quick_evaluate()

    def _on_manual_move(self, s: str):
        try:
            m = chess.Move.from_uci(s)
            if m in self.game_state.board.legal_moves:
                self._make_move(m)
                return
        except Exception:
            pass
        try:
            m = self.game_state.board.parse_san(s)
            if m in self.game_state.board.legal_moves:
                self._make_move(m)
                return
        except Exception:
            pass
        QMessageBox.warning(self, "Error", f"Invalid move: {s}")

    def _on_board_move(self, m: chess.Move):
        self._make_move(m)

    def _on_clear(self):
        self._stop_analysis()
        self._stop_quick_eval(hard=True)
        self.game_state.clear()
        self.board.update()
        self.board.set_move_classification(None, None)
        self.eval_bar.clear()
        self.move_list.refresh()
        self.board.clear_arrow()
        self.board.set_last_move(None)
        self.book_indicator.setText("")
        self.status_label.setText("Ready")
        self._quick_evaluate()

    def _on_move_selected(self, idx: int):
        if not self.game_state.moves:
            self.board.update()
            self.eval_bar.clear()
            self.board.clear_arrow()
            self.board.set_last_move(None)
            self.book_indicator.setText("")
            self.status_label.setText("Ready")
            return

        if idx < 0 or idx >= len(self.game_state.moves):
            idx = max(0, min(idx, len(self.game_state.moves) - 1))

        self.game_state.go_to_move(idx)
        self._update_display_after_navigation(scroll_history=False)

    def _on_branch_activated(self):
        branches = self.game_state.branches
        if not branches:
            return

        self._stop_quick_eval()
        self.game_state.activate_branch(branches[-1])

        self.board.update()
        self.eval_bar.clear()
        self.move_list.refresh(select_index=self.game_state.current_move_index, scroll=True)
        self.board.clear_arrow()
        self._skip_live = True
        cur = self.game_state.current_move
        idx = self.game_state.current_move_index
        if cur:
            self.status_label.setText(f"Variant: {cur.san}")

            if idx == 0:
                board_before = self.game_state.get_position_at(-1)
            else:
                board_before = self.game_state.get_position_at(idx - 1)

            is_capture = board_before.is_capture(cur.move)
            is_castle = board_before.is_castling(cur.move)

            board_before.push(cur.move)
            is_checkmate = board_before.is_checkmate()
            is_check = board_before.is_check()
            board_before.pop()

            self.sound_manager.play_move(
                capture=is_capture,
                check=is_check,
                checkmate=is_checkmate,
                castle=is_castle,
            )

        self._quick_evaluate()

    def _start_analysis(self, _):
        self._stop_analysis()
        self._skip_live = False

        with QMutexLocker(self._eval_mutex):
            self._quick_eval_pending = False
            if self._quick_eval_timer:
                self._quick_eval_timer.stop()
                self._quick_eval_timer = None

        ep = self.input_panel.get_engine_path()
        pr = self.input_panel.get_protocol()
        if not self.game_state.moves:
            QMessageBox.warning(
                self, "Warning", "No moves to analyze. Load PGN or make moves first."
            )
            return
        if not ep:
            QMessageBox.warning(self, "Engine Error", "No engine found. Please select an engine.")
            return

        self.input_panel.set_analysis_running(True)

        self._debug(
            f"Starting analysis: engine={ep}, protocol={pr.value}, "
            f"moves={len(self.game_state.moves)}"
        )

        self._stop_quick_eval(hard=True)

        self.analysis = AnalysisEngine(
            self.game_state, ep, pr, self.classifier, use_nnue=self.input_panel.get_nnue()
        )
        self.analysis.time_per_move = self.input_panel.get_time_per_move()
        self.analysis.depth = self.input_panel.get_depth()
        self.analysis.skip_analyzed = self.input_panel.get_skip_analyzed()

        pending = self.analysis.pending_move_count()
        if pending < len(self.game_state.moves):
            self._debug(
                f"{len(self.game_state.moves) - pending} move(s) already analyzed, {pending} to go"
            )

        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(len(self.game_state.moves))
        self.progress_bar.setValue(0)

        self.analysis.live_updated.connect(self._on_live_update)
        self.analysis.move_analyzed.connect(self._on_move_analyzed)
        self.analysis.progress_changed.connect(self._on_analysis_progress)
        self.analysis.analysis_complete.connect(self._on_analysis_complete)
        self.analysis.analysis_error.connect(self._on_analysis_error)
        self.analysis.engine_output.connect(self._debug)

        self.status_label.setText("Analyzing...")
        self.analysis.start_analysis()

    def _stop_analysis(self):
        if self.analysis:
            try:
                self.analysis.stop()
            except Exception:
                pass
            for s in (
                "move_analyzed",
                "progress_changed",
                "analysis_complete",
                "live_updated",
                "analysis_error",
                "engine_output",
            ):
                try:
                    getattr(self.analysis, s).disconnect()
                except Exception:
                    pass
            self.analysis = None
        self.progress_bar.setVisible(False)
        self.input_panel.on_analysis_complete()
        self.status_label.setText("Analysis stopped")

    def _quick_evaluate(self):
        try:
            with QMutexLocker(self._eval_mutex):
                if self._quick_eval_pending:
                    if self._quick_eval_timer:
                        self._quick_eval_timer.stop()
                    self._quick_eval_timer.start(100)
                    return
                self._quick_eval_pending = True

            if self.analysis is not None:
                with QMutexLocker(self._eval_mutex):
                    self._quick_eval_pending = False
                return

            if self._quick_eval_timer is None:
                self._quick_eval_timer = QTimer()
                self._quick_eval_timer.setSingleShot(True)
                self._quick_eval_timer.timeout.connect(self._do_quick_evaluate)
            else:
                self._quick_eval_timer.stop()

            self._quick_eval_timer.start(100)
        except Exception as e:
            print(f"Quick evaluate error (non-critical): {e}")
            with QMutexLocker(self._eval_mutex):
                self._quick_eval_pending = False

    def _do_quick_evaluate(self):
        with QMutexLocker(self._eval_mutex):
            self._quick_eval_pending = False
            self._quick_eval_timer = None

        if self.analysis is not None:
            return

        try:
            board = self.game_state.board
            if board.is_checkmate():
                if board.turn == chess.WHITE:
                    self.eval_bar.set_eval(mate=-1, depth=0)
                else:
                    self.eval_bar.set_eval(mate=1, depth=0)
                return
            if board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw():
                self.eval_bar.set_eval(score_cp=0.0, depth=0)
                return

            ep = self.input_panel.get_engine_path()
            pr = self.input_panel.get_protocol()

            if not ep:
                return

            if self.quick_eval is None:
                self.quick_eval = QuickEvaluator(ep, pr, movetime_ms=1500)
                self.quick_eval.eval_ready.connect(self._on_quick_eval)
                self.quick_eval.engine_output.connect(self._debug)
            else:
                self.quick_eval.update_settings(ep, pr, movetime_ms=1500)

            self.quick_eval.evaluate_infinite(self.game_state.board)
        except Exception as e:
            print(f"Quick evaluate error (non-critical): {e}")

    def _on_quick_eval(self, ev, bm, side, fen):
        if self.quick_eval is None:
            return

        with QMutexLocker(self._eval_mutex):
            if self.analysis is not None:
                return

        if fen is not None and fen != self.game_state.board.fen():
            return

        self._last_live_eval = ev
        self._last_live_best_move = bm
        self._last_live_fen = self.game_state.board.fen()

        score_cp = ev.score_cp
        mate = ev.mate
        if side == chess.BLACK:
            if score_cp is not None:
                score_cp = -score_cp
            if mate is not None:
                mate = -mate

        if self._ready_to_paint():
            self.eval_bar.set_eval(score_cp=score_cp, mate=mate, depth=ev.depth or 0)
            self._set_best_move_arrow(bm)

        if score_cp is not None:
            display = f"{score_cp / 100.0:+.2f}"
        elif ev.mate is not None:
            display = f"#{ev.mate}"
        else:
            display = "?"

        if self.game_state.current_move:
            self.status_label.setText(
                f"Move {self.game_state.current_move.move_number}: {display} (depth={ev.depth})"
            )

    def _stop_quick_eval(self, hard: bool = False):
        with QMutexLocker(self._eval_mutex):
            self._quick_eval_pending = False
            if self._quick_eval_timer:
                self._quick_eval_timer.stop()
                self._quick_eval_timer = None

        if self.quick_eval:
            if hard:
                try:
                    self.quick_eval.stop()
                except Exception:
                    pass
                self.quick_eval = None
            else:
                try:
                    self.quick_eval.stop_analysis_only()
                except Exception:
                    pass

    def _on_analysis_progress(self, cur: int, total: int):
        self.progress_bar.setValue(cur)
        self.status_label.setText(f"Analyzing move {cur}/{total}")

    def _on_move_analyzed(self, md):
        try:
            idx = next(i for i, move in enumerate(self.game_state.moves) if move is md)
        except StopIteration:
            self.move_list.refresh(scroll=False)
            return

        self.move_list.refresh_move(idx)
        self.move_list.select_move(idx, emit_signal=True, scroll=False)

        if idx == 0:
            board = self.game_state.get_position_at(-1)
        else:
            board = self.game_state.get_position_at(idx - 1)

        is_capture = board.is_capture(md.move)
        is_castle = board.is_castling(md.move)
        board.push(md.move)
        is_checkmate = board.is_checkmate()
        is_check = board.is_check()
        board.pop()

        self.sound_manager.play_move(
            capture=is_capture,
            check=is_check,
            checkmate=is_checkmate,
            castle=is_castle,
        )

    def _on_analysis_complete(self):
        self.progress_bar.setVisible(False)
        self.input_panel.on_analysis_complete()
        last_idx = self.game_state.current_move_index
        self.analysis = None
        if self.game_state.moves:
            if last_idx >= 0 and last_idx < len(self.game_state.moves):
                self._on_move_selected(last_idx)
            else:
                self._on_move_selected(0)
        self.status_label.setText("Analysis complete")
        self._debug("Analysis completed successfully")
        self._quick_evaluate()

    def _on_analysis_error(self, msg: str):
        self.progress_bar.setVisible(False)
        self.input_panel.on_analysis_complete()
        self.status_label.setText(f"Error: {msg}")
        self._debug(f"ANALYSIS ERROR: {msg}")
        QMessageBox.warning(self, "Analysis Error", msg)

    def _on_live_update(
        self, ev: MoveEval, bm: chess.Move | None, side: chess.Color, fen: str = ""
    ):
        if self._skip_live:
            self._skip_live = False
            return

        if fen and fen != self.game_state.board.fen():
            return

        score_cp = ev.score_cp
        mate = ev.mate
        if side == chess.BLACK:
            if score_cp is not None:
                score_cp = -score_cp
            if mate is not None:
                mate = -mate

        if self._ready_to_paint():
            self.eval_bar.set_eval(score_cp=score_cp, mate=mate, depth=ev.depth or 0)
            self._set_best_move_arrow(bm)

            if score_cp is not None:
                display = f"{score_cp / 100.0:+.2f}"
            elif ev.mate is not None:
                display = f"#{ev.mate}"
            else:
                display = "?"
            self.status_label.setText(f"Analysis: {display} (depth={ev.depth})")

    def _set_best_move_arrow(self, best_move: chess.Move | None):
        if best_move is None or best_move not in self.game_state.board.legal_moves:
            self.board.clear_arrow()
            return

        self.board.set_best_move_arrow(best_move.from_square, best_move.to_square)

    def _menu_load_pgn(self):
        fp, _ = QFileDialog.getOpenFileName(
            self, "Load PGN", "", "PGN Files (*.pgn);;All Files (*.*)"
        )
        if fp:
            try:
                with open(fp, encoding="utf-8") as f:
                    self._on_pgn_loaded(f.read())
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to load PGN: {e}")

    def closeEvent(self, event):
        self._stop_analysis()
        self._stop_quick_eval(hard=True)
        event.accept()
