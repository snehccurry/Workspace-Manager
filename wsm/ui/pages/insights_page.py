"""Insights page: your desktop habits over the last 7 or 30 days, from local data only.

Stat cards (switches, time tracked, estimated time saved, streak) with the change from the period
before, time and switches per day, time per desktop, how you switch, your most used macros and
shortcuts, and when in the week you work. Export as CSV or JSON.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from wsm.core import analytics as an
from wsm.core.models import SOURCE_LABELS
from wsm.core.timefmt import WEEKDAYS_SHORT, fmt_duration
from wsm.data import export
from wsm.ui import dialogs
from wsm.ui.pages._kit import LazyRefresh
from wsm.ui.widgets.banner import InlineBanner
from wsm.ui.widgets.buttons import Button, LinkButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.charts import Bar, BarChart, HBarItem, HBarList, Heatmap
from wsm.ui.widgets.chips import SegmentedControl
from wsm.ui.widgets.empty_state import EmptyState
from wsm.ui.widgets.labels import Caption
from wsm.ui.widgets.menu import Menu
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.stat_card import StatCard

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["InsightsPage", "period_bounds"]

log = logging.getLogger(__name__)

RANGES = ((7, "7 days"), (30, "30 days"))


def period_bounds(today: date, days: int) -> tuple[date, date, date, date]:
    """``(start, end, previous start, previous end)`` for the last *days* days ending today."""
    start = today - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    return start, today, prev_end - timedelta(days=days - 1), prev_end


def _count(n: float) -> str:
    return f"{int(round(n)):,}"


class InsightsPage(LazyRefresh, QWidget):
    """Charts and totals for the chosen range."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._days = 7
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(1040, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        self.range = SegmentedControl(RANGES, 7)
        self.range.valueChanged.connect(self._on_range)
        self.export_btn = Button("Export", "secondary", "download")
        self.export_btn.clicked.connect(self._export_menu)
        lay.addWidget(
            PageHeader(
                "Insights",
                [self.range, self.export_btn],
                subtitle="Recorded on this computer only. Nothing is sent anywhere.",
            )
        )
        self.off_banner = InlineBanner(
            "info",
            "Usage tracking is off, so nothing new is recorded.",
            [("Turn it on", lambda: ctx.settings.update(tracking_enabled=True))],
            icon="info",
        )
        lay.addWidget(self.off_banner)

        stats = QHBoxLayout()
        stats.setSpacing(16)
        self.stat_switches = StatCard("Desktop switches")
        self.stat_time = StatCard("Time tracked")
        self.stat_saved = StatCard("Time saved (estimate)")
        self.stat_streak = StatCard("Streak")
        for card in (self.stat_switches, self.stat_time, self.stat_saved, self.stat_streak):
            stats.addWidget(card, 1)
        self.stats_box = QWidget()
        self.stats_box.setLayout(stats)
        stats.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stats_box)

        self.assumption = Caption("")
        self.assumption.setWordWrap(True)
        arow = QHBoxLayout()
        arow.setSpacing(8)
        arow.addWidget(self.assumption, 1)
        change = LinkButton("Change the assumption")
        change.clicked.connect(lambda: ctx.events.navigate.emit("settings"))
        arow.addWidget(change, 0, Qt.AlignmentFlag.AlignTop)
        self.assumption_box = QWidget()
        self.assumption_box.setLayout(arow)
        arow.setContentsMargins(4, 0, 4, 0)
        lay.addWidget(self.assumption_box)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.time_chart = BarChart()
        self.time_chart.setMinimumHeight(220)
        self.time_card = Card("Time per day", "Active time on your desktops (idle time left out)")
        self.time_card.body.addWidget(self.time_chart)
        self.switch_chart = BarChart()
        self.switch_chart.set_unit("count")
        self.switch_chart.setMinimumHeight(220)
        self.switch_card = Card("Switches per day", "Every desktop switch, however it was made")
        self.switch_card.body.addWidget(self.switch_chart)
        grid.addWidget(self.time_card, 0, 0)
        grid.addWidget(self.switch_card, 0, 1)
        self.desk_list = HBarList()
        self.desk_list.set_empty_text("Nothing tracked yet")
        desk_card = Card("Time per desktop")
        desk_card.body.addWidget(self.desk_list)
        self.source_list = HBarList()
        self.source_list.set_empty_text("No switches yet")
        source_card = Card("How you switch")
        source_card.body.addWidget(self.source_list)
        grid.addWidget(desk_card, 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(source_card, 1, 1, Qt.AlignmentFlag.AlignTop)
        self.macro_list = HBarList()
        self.macro_list.set_empty_text("No macros run yet")
        macro_card = Card("Top macros")
        macro_card.body.addWidget(self.macro_list)
        self.key_list = HBarList()
        self.key_list.set_empty_text("No shortcuts used yet")
        key_card = Card("Top shortcuts")
        key_card.body.addWidget(self.key_list)
        grid.addWidget(macro_card, 2, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(key_card, 2, 1, Qt.AlignmentFlag.AlignTop)
        self.charts = QWidget()
        self.charts.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.charts)
        self.heatmap = Heatmap()
        self.heat_card = Card("When you work", "Tracked time by weekday and hour")
        self.heat_card.body.addWidget(self.heatmap)
        lay.addWidget(self.heat_card)

        self.empty = EmptyState(
            "chart",
            "Nothing to show yet",
            "Insights fill in as you use your desktops: time on each, how you switch, which macros "
            "you run. Check back after a day of work.",
        )
        lay.addWidget(self.empty)

        ctx.events.data_changed.connect(lambda kind: self.mark_dirty() if kind in ("history", "all") else None)
        ctx.settings.changed.connect(lambda key: self.mark_dirty() if key in ("tracking_enabled", "seconds_saved_per_action") else None)
        if ctx.tracker is not None:
            ctx.tracker.recorded.connect(self.mark_dirty)
        self.refresh()

    def _on_range(self, value: object) -> None:
        self._days = int(value)  # type: ignore[arg-type]
        self.refresh()

    def set_range(self, days: int) -> None:
        """7 or 30 (tests, screenshots)."""
        self._days = days
        self.range.set_value(days)
        self.refresh()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """Recompute everything for the chosen range."""
        ctx = self._ctx
        days = self._days
        today = ctx.today()
        start, end, pstart, pend = period_bounds(today, days)
        repo = ctx.repo
        spans = repo.spans(pstart, end)
        switches = repo.switches(pstart, end)
        actions = repo.actions(pstart, end)
        per = ctx.settings.seconds_saved_per_action
        cur = an.summarize(spans, switches, actions, start, end, per)
        prev = an.summarize(spans, switches, actions, pstart, pend, per)
        streak_from = today - timedelta(days=400)
        current, best = an.streaks(an.active_days(repo.spans(streak_from, today), repo.switches(streak_from, today)), today)
        self.off_banner.setVisible(not ctx.settings.tracking_enabled)
        has_any = repo.first_activity() is not None
        for w in (self.stats_box, self.assumption_box, self.charts, self.heat_card):
            w.setVisible(has_any)
        self.empty.setVisible(not has_any)
        self.export_btn.setEnabled(has_any)
        if not has_any:
            return
        label = f"vs previous {days} days"
        self.stat_switches.set_number(cur.switches, _count)
        self.stat_switches.set_delta(an.relative_delta(cur.switches, prev.switches), label)
        self.stat_time.set_number(cur.tracked_seconds, fmt_duration)
        self.stat_time.set_delta(an.relative_delta(cur.tracked_seconds, prev.tracked_seconds), label)
        self.stat_saved.set_number(cur.saved_seconds, fmt_duration)
        self.stat_saved.set_delta(an.relative_delta(cur.saved_seconds, prev.saved_seconds), label)
        self.stat_saved.setToolTip(f"{cur.saved_seconds / max(1, per):,.0f} actions × {per} s" if per else "Set to 0 s per action")
        self.stat_streak.set_number(current, lambda v: f"{int(v)} day{'s' if int(v) != 1 else ''}")
        self.stat_streak.set_delta(None, f"Best: {best} day{'s' if best != 1 else ''}")
        self.assumption.setText(an.saved_assumption_text(per, settings_hint=False))

        dates = an.date_range(start, end)
        times = an.daily_time(spans, start, end)
        counts = an.daily_switches(switches, start, end)

        def label_for(d: date, i: int) -> str:
            if days <= 7:
                return WEEKDAYS_SHORT[d.weekday()]
            return str(d.day) if i % 5 == 0 or d == end else ""

        def title_for(d: date) -> str:
            return f"{WEEKDAYS_SHORT[d.weekday()]} {d.day} {d.strftime('%b')}"

        self.time_chart.set_data([Bar(v, label_for(d, i), title_for(d)) for i, (d, v) in enumerate(zip(dates, times, strict=True))])
        self.switch_chart.set_data([Bar(float(v), label_for(d, i), title_for(d)) for i, (d, v) in enumerate(zip(dates, counts, strict=True))])
        self.desk_list.set_items([HBarItem(name, secs, fmt_duration(secs)) for name, secs in an.time_per_desktop(spans, start, end)[:8]])
        self.source_list.set_items(
            [HBarItem(SOURCE_LABELS.get(src, src), float(n), f"{n:,}") for src, n in an.switches_by_source(switches, start, end)]
        )
        self.macro_list.set_items([HBarItem(name, float(n), f"{n:,} run{'s' if n != 1 else ''}") for name, n in an.top_actions(actions, "macro", start, end)])
        self.key_list.set_items([HBarItem(name, float(n), f"{n:,}×") for name, n in an.top_actions(actions, "hotkey", start, end)])
        matrix = an.hour_matrix(spans, start, end)
        self.heatmap.set_data(matrix, enough=cur.active_days >= 3)

    # ------------------------------------------------------------------ export
    def _export_menu(self) -> None:
        menu = Menu(self, delete_on_hide=True)
        menu.add_action(f"Switches, last {self._days} days (CSV)", lambda: self._export("switches"), icon="download")
        menu.add_action(f"Time per desktop and day, last {self._days} days (CSV)", lambda: self._export("time"), icon="download")
        menu.add_action("Everything (JSON)", lambda: self._export("json"), icon="download")
        menu.popup_below(self.export_btn, "right")

    def _export(self, kind: str) -> None:
        from wsm import paths

        ctx = self._ctx
        today = ctx.today()
        start, end, _ps, _pe = period_bounds(today, self._days)
        names = {
            "switches": (f"wsm-switches-{start}-{end}.csv", "CSV files (*.csv)"),
            "time": (f"wsm-time-{start}-{end}.csv", "CSV files (*.csv)"),
            "json": (f"wsm-export-{today}.json", "JSON files (*.json)"),
        }
        default, filt = names[kind]
        target = dialogs.get_save_path(self, "Export", str(paths.exports_dir() / default), filt)
        if not target:
            return
        try:
            if kind == "switches":
                text = export.switches_csv(ctx.repo, start, end)
            elif kind == "time":
                text = export.time_csv(ctx.repo, start, end)
            else:
                from wsm.data.repository import iso

                text = export.everything_json(ctx.repo, iso(ctx.clock.now()))
            export.write_text(target, text)
        except OSError as err:
            ctx.toast(f"Couldn't write the file: {err.strerror or err}", "error")
            return
        ctx.toast("Exported", "success")
