from __future__ import annotations

import threading
from unittest.mock import patch

import chess
import pytest
from PyQt6.QtCore import QTimer

from deepsight.engine_manager import EngineProtocol
from deepsight.quick_evaluator import QuickEvaluator


class FakeEngine:
    def __init__(self, engine_path: str = "fake", protocol: EngineProtocol = EngineProtocol.UCI):
        self.engine_path = engine_path
        self.protocol = protocol
        self._ready = False
        self.started = False
        self.set_position_called = False
        self.analysis_started = False
        self._start_blocker = threading.Event()

    def start(self) -> bool:
        self.started = True
        self._start_blocker.wait(timeout=5)
        self._ready = True
        return True

    def set_position(self, board: chess.Board):
        self.set_position_called = True
        self.board = board

    def get_output(self):
        return []

    def start_analysis(self, movetime=None, infinite=False):
        self.analysis_started = True

    def stop_analysis(self):
        pass

    def stop(self):
        self.started = False
        self._ready = False


@pytest.fixture(scope="module")
def app():
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
    except Exception as exc:
        pytest.skip(f"no GUI platform available: {exc}")
    return app


def test_ensure_started_returns_false_then_true(app):
    with patch("deepsight.quick_evaluator.EngineManager", FakeEngine):
        qe = QuickEvaluator("fake", EngineProtocol.UCI)
        assert qe.ensure_started() is False
        qe._engine._start_blocker.set()
        assert qe._start_done.wait(timeout=5)
        assert qe._engine is not None
        assert qe._engine._ready is True
        assert qe.ensure_started() is True
        qe.stop()


def test_evaluate_queues_pending_when_engine_not_ready(app):
    with patch("deepsight.quick_evaluator.EngineManager", FakeEngine):
        qe = QuickEvaluator("fake", EngineProtocol.UCI)
        board = chess.Board()
        qe.evaluate(board)
        assert qe._engine is not None
        assert not qe._start_done.is_set()
        assert qe._pending_board is not None
        assert isinstance(qe._timer, QTimer)
        qe._engine._start_blocker.set()
        qe._start_done.wait(timeout=5)
        qe.stop()
