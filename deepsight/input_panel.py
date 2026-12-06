from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .engine_manager import EngineProtocol
from .engine_registry import get_engine_display_name, get_engine_short_name, list_engine_types
from .models.game_state import GameState

BUTTON_HEIGHT = 28


class InputPanel(QWidget):
    pgn_loaded = pyqtSignal(str)
    fen_loaded = pyqtSignal(str)
    analysis_started = pyqtSignal(str)
    analysis_stopped = pyqtSignal()
    move_input = pyqtSignal(str)
    clear_requested = pyqtSignal()
    engine_changed = pyqtSignal()

    def __init__(self, game_state: GameState, sound_manager=None, parent=None):
        super().__init__(parent)
        self.game_state = game_state
        self.sound_manager = sound_manager

        self._engine_type = "ember"
        self._external_engine_path: str | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        title = QLabel("DeepSight")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title.setStyleSheet("color: #4a9eff;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        engine_group = QGroupBox("Engine")
        engine_layout = QVBoxLayout(engine_group)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Engine:"))
        self.engine_type_combo = QComboBox()
        for engine_type in list_engine_types():
            self.engine_type_combo.addItem(get_engine_display_name(engine_type), engine_type)
        self.engine_type_combo.currentIndexChanged.connect(self._on_engine_type_changed)
        type_row.addWidget(self.engine_type_combo, 1)
        engine_layout.addLayout(type_row)

        self.external_row = QWidget()
        ext_row_layout = QHBoxLayout(self.external_row)
        ext_row_layout.setContentsMargins(0, 0, 0, 0)
        self.external_path_label = QLabel("No external engine selected")
        self.external_path_label.setStyleSheet("color: #aaa; padding: 4px; font-size: 11px;")
        ext_row_layout.addWidget(self.external_path_label, 1)
        self.btn_select_external = QPushButton("Browse...")
        self.btn_select_external.clicked.connect(
            lambda: self._ui_click_and(self._select_external_engine)
        )
        ext_row_layout.addWidget(self.btn_select_external)
        self.external_row.setVisible(False)
        engine_layout.addWidget(self.external_row)

        proto_row = QHBoxLayout()
        proto_row.addWidget(QLabel("Protocol:"))
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItems(["UCI", "XBoard"])
        proto_row.addWidget(self.protocol_combo)
        proto_row.addStretch()
        engine_layout.addLayout(proto_row)

        self.engine_status_label = QLabel("")
        self.engine_status_label.setStyleSheet("color: #4a9eff; font-size: 11px; padding: 2px;")
        engine_layout.addWidget(self.engine_status_label)

        layout.addWidget(engine_group)

        pgn_group = QGroupBox("PGN Input")
        pgn_layout = QVBoxLayout(pgn_group)

        self.btn_load_pgn = QPushButton("Load PGN File...")
        self.btn_load_pgn.clicked.connect(lambda: self._ui_click_and(self._load_pgn_file))
        pgn_layout.addWidget(self.btn_load_pgn)

        self.pgn_text = QTextEdit()
        self.pgn_text.setPlaceholderText("Paste PGN here...")
        self.pgn_text.setMaximumHeight(100)
        self.pgn_text.setStyleSheet("""
            QTextEdit { background-color: #1a1a1a; color: #ddd; border: 1px solid #444;
                        border-radius: 4px; padding: 4px; }
        """)
        pgn_layout.addWidget(self.pgn_text)

        pgn_buttons = QHBoxLayout()
        self.btn_parse_pgn = QPushButton("Load PGN")
        self.btn_parse_pgn.clicked.connect(lambda: self._ui_click_and(self._parse_pgn))
        pgn_buttons.addWidget(self.btn_parse_pgn)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.clicked.connect(lambda: self._ui_click_and(self.clear_requested.emit))
        pgn_buttons.addWidget(self.btn_clear)
        pgn_layout.addLayout(pgn_buttons)

        layout.addWidget(pgn_group)

        fen_group = QGroupBox("FEN Position")
        fen_layout = QHBoxLayout(fen_group)
        self.fen_input = QLineEdit()
        self.fen_input.setPlaceholderText("Enter FEN...")
        self.fen_input.setStyleSheet(
            "background-color: #1a1a1a; color: #ddd; border: 1px solid #444;"
            "border-radius: 4px; padding: 4px;"
        )
        fen_layout.addWidget(self.fen_input)
        self.btn_load_fen = QPushButton("Set Position")
        self.btn_load_fen.clicked.connect(lambda: self._ui_click_and(self._load_fen))
        fen_layout.addWidget(self.btn_load_fen)
        layout.addWidget(fen_group)

        move_group = QGroupBox("Manual Move")
        move_layout = QHBoxLayout(move_group)
        self.move_input_field = QLineEdit()
        self.move_input_field.setPlaceholderText("e.g., e2e4 or e4")
        self.move_input_field.setStyleSheet(
            "background-color: #1a1a1a; color: #ddd; border: 1px solid #444;"
            "border-radius: 4px; padding: 4px;"
        )
        move_layout.addWidget(self.move_input_field)
        self.btn_send_move = QPushButton("Make Move")
        self.btn_send_move.clicked.connect(lambda: self._ui_click_and(self._send_manual_move))
        move_layout.addWidget(self.btn_send_move)
        layout.addWidget(move_group)

        analysis_group = QGroupBox("Analysis")
        analysis_layout = QVBoxLayout(analysis_group)

        time_layout = QFormLayout()
        self.time_spin = QDoubleSpinBox()
        self.time_spin.setMinimumHeight(20)
        self.time_spin.setRange(0.1, 60.0)
        self.time_spin.setSingleStep(0.1)
        self.time_spin.setDecimals(1)
        self.time_spin.setValue(1.0)
        self.time_spin.setSuffix(" sec")
        self.time_spin.setStyleSheet(
            "background-color: #1a1a1a; color: #ddd; border: 1px solid #444;"
            "border-radius: 4px; padding: 1px;"
        )
        time_layout.addRow("Time/move:", self.time_spin)
        analysis_layout.addLayout(time_layout)

        depth_layout = QFormLayout()
        self.depth_spin = QSpinBox()
        self.depth_spin.setMinimumHeight(20)
        self.depth_spin.setRange(0, 99)
        self.depth_spin.setValue(0)
        self.depth_spin.setSpecialValueText("Auto")
        self.depth_spin.setStyleSheet(
            "background-color: #1a1a1a; color: #ddd; border: 1px solid #444;"
            "border-radius: 4px; padding: 1px;"
        )
        depth_layout.addRow("Depth:", self.depth_spin)
        analysis_layout.addLayout(depth_layout)

        self.nnue_check = QCheckBox("Use NNUE")
        self.nnue_check.setChecked(True)
        self.nnue_check.setStyleSheet("color: #ccc;")
        analysis_layout.addWidget(self.nnue_check)

        self.skip_analyzed_check = QCheckBox("Skip analyzed moves")
        self.skip_analyzed_check.setChecked(True)
        self.skip_analyzed_check.setToolTip(
            "Only evaluate moves that have no result yet, or whose position or settings changed"
        )
        self.skip_analyzed_check.setStyleSheet("color: #ccc;")
        analysis_layout.addWidget(self.skip_analyzed_check)

        analysis_buttons = QHBoxLayout()
        analysis_buttons.setSpacing(6)

        self.btn_start = QPushButton("Start")
        self.btn_start.clicked.connect(lambda: self._ui_click_and(self._start_analysis))
        self.btn_start.setMinimumHeight(BUTTON_HEIGHT)
        self.btn_start.setStyleSheet("""
            QPushButton { background-color: #2a6e3f; color: #fff; padding: 4px 8px;
                          border-radius: 4px; }
            QPushButton:hover { background-color: #3a8e5f; }
            QPushButton:disabled { background-color: #333; color: #666; }
        """)
        analysis_buttons.addWidget(self.btn_start)

        self.btn_stop = QPushButton("Stop")
        self.btn_stop.clicked.connect(lambda: self._ui_click_and(self.analysis_stopped.emit))
        self.btn_stop.setEnabled(False)
        self.btn_stop.setMinimumHeight(BUTTON_HEIGHT)
        self.btn_stop.setStyleSheet("""
            QPushButton { background-color: #8b3a3a; color: #fff; padding: 4px 8px;
                          border-radius: 4px; }
            QPushButton:hover { background-color: #b54a4a; }
            QPushButton:disabled { background-color: #333; color: #666; }
        """)
        analysis_buttons.addWidget(self.btn_stop)

        self.btn_flip = QPushButton("Flip")
        self.btn_flip.setMinimumHeight(BUTTON_HEIGHT)
        self.btn_flip.setStyleSheet("""
            QPushButton { background-color: #3a3a5a; color: #ddd; padding: 4px 8px;
                          border-radius: 4px; }
            QPushButton:hover { background-color: #5a5a8a; }
        """)
        self.btn_flip.clicked.connect(lambda: self._ui_click_and(self._flip_board))
        analysis_buttons.addWidget(self.btn_flip)

        analysis_layout.addLayout(analysis_buttons)
        layout.addWidget(analysis_group)

        self.setStyleSheet("""
            QLabel, QCheckBox, QRadioButton { color: #ddd; }
            QGroupBox { color: #ccc; border: 1px solid #444; border-radius: 4px;
                        margin-top: 8px; padding: 8px; }
            QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top center;
                               padding: 0 8px; }
            QPushButton { background-color: #333; color: #ccc; border: 1px solid #555;
                          border-radius: 4px; padding: 4px 8px; }
            QPushButton:hover { background-color: #444; }
            QComboBox { background-color: #1a1a1a; color: #ddd; border: 1px solid #444;
                        border-radius: 4px; padding: 2px; }
        """)

        layout.addStretch()

        self._update_engine_status()

    def _ui_click_and(self, func):
        if self.sound_manager:
            self.sound_manager.play_ui_click()
        func()

    def _on_engine_type_changed(self, index: int):
        self._ui_click_and(self._do_engine_type_changed)

    def _do_engine_type_changed(self):
        engine_type = self.engine_type_combo.currentData()
        self._engine_type = engine_type
        self.external_row.setVisible(engine_type == "external")
        self._update_engine_status()
        self.engine_changed.emit()

    def _select_external_engine(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Chess Engine", "", "Engines (*.exe *);;All Files (*.*)"
        )
        if file_path:
            self._external_engine_path = file_path
            name = Path(file_path).name
            self.external_path_label.setText(name)
            self._update_engine_status()

    def _update_engine_status(self):
        from .engine_registry import get_engine_path as resolve_engine_path

        if self._engine_type in ("ember", "stockfish"):
            name = get_engine_short_name(self._engine_type)
            if resolve_engine_path(self._engine_type):
                self.engine_status_label.setText(f"{name} ready")
            else:
                self.engine_status_label.setText(f"{name} missing")
        elif self._engine_type == "external":
            if self._external_engine_path:
                name = Path(self._external_engine_path).name
                self.engine_status_label.setText(f"External: {name}")
            else:
                self.engine_status_label.setText("Select an external engine")

    def _load_pgn_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Load PGN", "", "PGN Files (*.pgn);;All Files (*.*)"
        )
        if file_path:
            try:
                with open(file_path, encoding="utf-8") as f:
                    content = f.read()
                self.pgn_text.setText(content)
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to load PGN: {e}")

    def _parse_pgn(self):
        text = self.pgn_text.toPlainText().strip()
        if text:
            self.pgn_loaded.emit(text)

    def _load_fen(self):
        fen = self.fen_input.text().strip()
        if fen:
            self.fen_loaded.emit(fen)

    def _send_manual_move(self):
        move_str = self.move_input_field.text().strip()
        if move_str:
            self.move_input.emit(move_str)
            self.move_input_field.clear()

    def _flip_board(self):
        parent = self.parent()
        while parent is not None:
            if hasattr(parent, "board") and hasattr(parent.board, "flip_board"):
                parent.board.flip_board()
                break
            parent = parent.parent()

    def _start_analysis(self):
        self.analysis_started.emit("start")

    def on_analysis_complete(self):
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def set_analysis_running(self, running: bool):
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)

    def get_engine_type(self) -> str:
        return self._engine_type

    def get_engine_path(self) -> str | None:
        from .engine_registry import get_engine_path as resolve_engine_path

        path = resolve_engine_path(self._engine_type, self._external_engine_path)
        if path is not None:
            return path

        fallback = resolve_engine_path("ember")
        if fallback is not None:
            self._engine_type = "ember"
            return fallback

        return None

    def get_protocol(self) -> EngineProtocol:
        if self._engine_type in ("ember", "stockfish"):
            return EngineProtocol.UCI
        return (
            EngineProtocol.UCI
            if self.protocol_combo.currentText() == "UCI"
            else EngineProtocol.XBOARD
        )

    def get_time_per_move(self) -> int:
        return int(self.time_spin.value() * 1000)

    def get_depth(self) -> int | None:
        d = self.depth_spin.value()
        return d if d > 0 else None

    def get_nnue(self) -> bool:
        return self.nnue_check.isChecked()

    def get_skip_analyzed(self) -> bool:
        return self.skip_analyzed_check.isChecked()
