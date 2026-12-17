"""Layout construction for MainWindow."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ..timeline import Timeline


class UiMixin:
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Top bar: open button + source info
        top = QHBoxLayout()
        self.open_btn = QPushButton("Open video\u2026")
        self.open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_btn.clicked.connect(self._choose_video)
        self.source_label = QLabel("No video loaded")
        self.source_label.setStyleSheet("font-weight: 600;")
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: gray;")
        top.addWidget(self.open_btn)
        top.addWidget(self.source_label, 1)
        top.addWidget(self.info_label)
        root.addLayout(top)

        # Video surface
        self.video = QVideoWidget()
        self.video.setMinimumHeight(300)
        self.video.setStyleSheet("background-color: black;")
        self.video.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video.installEventFilter(self)  # click on video = play/pause
        root.addWidget(self.video, 1)

        # Timeline
        self.timeline = Timeline()
        self.timeline.seekRequested.connect(self._timeline_seek)
        root.addWidget(self.timeline)

        # Transport row
        transport = QHBoxLayout()
        transport.setSpacing(6)
        self.play_btn = QPushButton("Play")
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play_btn.setMinimumWidth(100)
        self.play_btn.clicked.connect(self.toggle_play)
        transport.addWidget(self.play_btn)

        self.transport_btns: list[QPushButton] = []
        for text, callback in (
            ("-5 s", lambda: self._seek_by(-5000)),
            ("-1 s", lambda: self._seek_by(-1000)),
            ("Frame \u25c0", lambda: self._step_frame(-1)),
            ("Frame \u25b6", lambda: self._step_frame(1)),
            ("+1 s", lambda: self._seek_by(1000)),
            ("+5 s", lambda: self._seek_by(5000)),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            transport.addWidget(button)
            self.transport_btns.append(button)

        self.fullscreen_btn = QPushButton("Fullscreen (F)")
        self.fullscreen_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fullscreen_btn.setToolTip("Watch the video fullscreen with only the video visible (F)")
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        transport.addWidget(self.fullscreen_btn)
        self.transport_btns.append(self.fullscreen_btn)

        transport.addStretch(1)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setFont(self._mono)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        transport.addWidget(self.time_label)
        root.addLayout(transport)

        # Mark row
        marks = QHBoxLayout()
        marks.setSpacing(8)
        self.start_btn = QPushButton("Mark start  (I)")
        self.start_btn.setStyleSheet(
            "QPushButton { background-color: #1e7d52; color: white; font-weight: 600;"
            " padding: 7px 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #7fa391; }"
        )
        self.end_btn = QPushButton("Mark end  (O)")
        self.end_btn.setStyleSheet(
            "QPushButton { background-color: #a33f3f; color: white; font-weight: 600;"
            " padding: 7px 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #a98b8b; }"
        )
        self.toggle_btn = QPushButton("Mark toggle  (M)")
        self.toggle_btn.setStyleSheet("QPushButton { font-weight: 600; padding: 7px 14px; }")
        self.cancel_btn = QPushButton("Cancel pending  (Esc)")
        self.cancel_btn.setToolTip("Discard the pending start mark")

        self.start_btn.clicked.connect(self.mark_start)
        self.end_btn.clicked.connect(self.mark_end)
        self.toggle_btn.clicked.connect(self.toggle_mark)
        self.cancel_btn.clicked.connect(self.cancel_pending)

        for button in (self.start_btn, self.end_btn, self.toggle_btn, self.cancel_btn):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setMinimumHeight(34)
            marks.addWidget(button)
        marks.addStretch(1)
        hint = QLabel("Space play \u00b7 \u2190/\u2192 \u00b11 s \u00b7 Shift \u00b15 s \u00b7 , . frame \u00b7 F fullscreen \u00b7 Del remove")
        hint.setStyleSheet("color: gray;")
        marks.addWidget(hint)
        root.addLayout(marks)

        # Segment list
        seg_header = QHBoxLayout()
        seg_header.addWidget(QLabel("Segments (joined in this order \u2014 double-click to preview one)"))
        seg_header.addStretch(1)
        self.total_label = QLabel("No segments yet")
        self.total_label.setStyleSheet("color: gray;")
        seg_header.addWidget(self.total_label)
        root.addLayout(seg_header)

        self.list = QListWidget()
        self.list.setMinimumHeight(120)
        self.list.setMaximumHeight(190)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemSelectionChanged.connect(self._on_selection_changed)
        self.list.itemDoubleClicked.connect(self._preview_item)
        root.addWidget(self.list)

        seg_buttons = QHBoxLayout()
        seg_buttons.setSpacing(6)
        self.use_start_btn = QPushButton("Playhead \u2192 start")
        self.use_start_btn.setToolTip("Set the selected segment's start to the current playhead position")
        self.use_start_btn.clicked.connect(self._use_playhead_start)
        self.use_end_btn = QPushButton("Playhead \u2192 end")
        self.use_end_btn.setToolTip("Set the selected segment's end to the current playhead position")
        self.use_end_btn.clicked.connect(self._use_playhead_end)
        self.up_btn = QPushButton("Move up")
        self.up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.down_btn = QPushButton("Move down")
        self.down_btn.clicked.connect(lambda: self._move_selected(1))
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton("Clear all")
        self.clear_btn.clicked.connect(self.clear_segments)

        self.selection_btns = [self.use_start_btn, self.use_end_btn, self.up_btn, self.down_btn, self.remove_btn]
        for button in (*self.selection_btns, self.clear_btn):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            seg_buttons.addWidget(button)
        seg_buttons.addStretch(1)
        root.addLayout(seg_buttons)

        # Output row
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(QLabel("Output:"))
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("output .mp4 path")
        out_row.addWidget(self.output_edit, 1)
        self.browse_btn = QPushButton("Browse\u2026")
        self.browse_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.browse_btn.clicked.connect(self._choose_output)
        out_row.addWidget(self.browse_btn)
        self.convert_btn = QPushButton("Convert")
        self.convert_btn.setMinimumWidth(150)
        self.convert_btn.setMinimumHeight(38)
        self.convert_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.convert_btn.setToolTip("Cut all marked segments and join them into the output file")
        self.convert_btn.setStyleSheet(
            "QPushButton { background-color: #2f81f7; color: white; font-weight: 700;"
            " font-size: 14px; border-radius: 4px; }"
            "QPushButton:disabled { background-color: #93a9c4; }"
        )
        self.convert_btn.clicked.connect(self.start_conversion)
        out_row.addWidget(self.convert_btn)
        root.addLayout(out_row)

        # Progress/result row
        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(260)
        self.progress.setVisible(False)
        self.result_label = QLabel("")
        self.result_label.setVisible(False)
        self.open_out_btn = QPushButton("Open video")
        self.open_out_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_out_btn.setVisible(False)
        self.open_out_btn.clicked.connect(self._open_output)
        self.open_dir_btn = QPushButton("Open folder")
        self.open_dir_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_dir_btn.setVisible(False)
        self.open_dir_btn.clicked.connect(self._open_output_folder)
        progress_row.addWidget(self.progress)
        progress_row.addWidget(self.result_label, 1)
        progress_row.addWidget(self.open_out_btn)
        progress_row.addWidget(self.open_dir_btn)
        root.addLayout(progress_row)
