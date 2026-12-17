"""Marking segments and managing the segment list for MainWindow."""

from __future__ import annotations

from PySide6.QtWidgets import QListWidgetItem, QMessageBox

from ...core import format_time
from ..utils import fmt_ms


class MarkingMixin:
    def mark_start(self) -> None:
        if self.source is None or self._locked():
            return
        self.preview_end = None
        self.pending_start = self._current_ms()
        self.timeline.set_pending(self.pending_start)
        self.timeline.set_position(self.pending_start)
        self._notify(
            f"Start marked at {fmt_ms(self.pending_start)} \u2014 mark the end with O (or M)", 8000
        )
        self._update_controls()

    def mark_end(self) -> None:
        if self.source is None or self._locked():
            return
        if self.pending_start is None:
            self._notify("Mark a start first (I or M)", 5000)
            return
        end = self._current_ms()
        if end <= self.pending_start:
            self._notify(
                "End must be after start \u2014 move the playhead forward, then press O", 6000
            )
            return
        self.segments.append((self.pending_start, end))
        self.pending_start = None
        self.preview_end = None
        self.timeline.set_pending(None)
        self._refresh_segments(select=len(self.segments) - 1)
        self._notify(
            f"Added part {len(self.segments)}: {fmt_ms(self.segments[-1][0])} \u2192 {fmt_ms(end)}", 5000
        )

    def toggle_mark(self) -> None:
        if self.pending_start is None:
            self.mark_start()
        else:
            self.mark_end()

    def cancel_pending(self) -> None:
        if self.pending_start is None:
            return
        self.pending_start = None
        self.timeline.set_pending(None)
        self._notify("Pending start cleared", 3000)
        self._update_controls()

    def _refresh_segments(self, select: int | None = None) -> None:
        if select is None:
            row = self.list.currentRow()
            select = row if 0 <= row < len(self.segments) else (0 if self.segments else -1)
        self.list.blockSignals(True)
        self.list.clear()
        for index, (start, end) in enumerate(self.segments):
            length = format_time((end - start) / 1000.0)
            item = QListWidgetItem(f"{index + 1:>2}.   {fmt_ms(start)}  \u2192  {fmt_ms(end)}      length {length}")
            item.setFont(self._mono)
            self.list.addItem(item)
        if 0 <= select < len(self.segments):
            self.list.setCurrentRow(select)
        self.list.blockSignals(False)
        self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        row = self._selected_index()
        self.timeline.set_segments(self.segments, row)
        if self.segments:
            total = sum(end - start for start, end in self.segments)
            plural = "part" if len(self.segments) == 1 else "parts"
            self.total_label.setText(f"{len(self.segments)} {plural} \u00b7 total {fmt_ms(total)}")
        else:
            self.total_label.setText("No segments yet")
        self._sync_fs_hud()
        self._update_controls()

    def _use_playhead_start(self) -> None:
        index = self._selected_index()
        if index < 0:
            return
        current = self._current_ms()
        start, end = self.segments[index]
        if current >= end:
            self._notify(
                f"Playhead ({fmt_ms(current)}) must be before the segment end ({fmt_ms(end)})", 6000
            )
            return
        self.segments[index] = (current, end)
        self._refresh_segments(select=index)
        self._notify(f"Part {index + 1} start set to {fmt_ms(current)}", 4000)

    def _use_playhead_end(self) -> None:
        index = self._selected_index()
        if index < 0:
            return
        current = self._current_ms()
        start, end = self.segments[index]
        if current <= start:
            self._notify(
                f"Playhead ({fmt_ms(current)}) must be after the segment start ({fmt_ms(start)})", 6000
            )
            return
        self.segments[index] = (start, current)
        self._refresh_segments(select=index)
        self._notify(f"Part {index + 1} end set to {fmt_ms(current)}", 4000)

    def _move_selected(self, delta: int) -> None:
        index = self._selected_index()
        target = index + delta
        if index < 0 or not 0 <= target < len(self.segments):
            return
        self.segments[index], self.segments[target] = self.segments[target], self.segments[index]
        self._refresh_segments(select=target)

    def remove_selected(self) -> None:
        if self.source is None or self._locked():
            return
        index = self._selected_index()
        if index < 0:
            return
        del self.segments[index]
        self._refresh_segments(select=min(index, len(self.segments) - 1))
        self._notify("Segment removed", 3000)

    def clear_segments(self) -> None:
        if self.source is None or self._locked() or not self.segments:
            return
        answer = QMessageBox.question(
            self, "ClippYer", f"Remove all {len(self.segments)} marked segments?"
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.segments = []
        self.pending_start = None
        self.timeline.set_pending(None)
        self._refresh_segments(select=-1)
