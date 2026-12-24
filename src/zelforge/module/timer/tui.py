"""Timer TUI, built on Textual.

Feature parity with the previous curses version: a list of timers on the
left, that timer's sessions (as cards) on the right, date/range navigation,
and start/stop with a title prompt. Ticks every second so an active
session's duration stays live without needing a keypress.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Label, ListItem, ListView, OptionList, Static
from textual.widgets.option_list import Option

from zelforge.core.tui.components import ConfirmScreen, PromptScreen, TitlePickerScreen

from . import service, storage


def run() -> None:
    """Run the timer TUI."""
    TimerApp().run()


def _format_duration(total_seconds: int) -> str:
    hours, remainder = divmod(max(total_seconds, 0), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02}m {seconds:02}s"
    return f"{minutes}m {seconds:02}s"


def _format_time(value: str, include_date: bool = False) -> str:
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    format_text = "%Y-%m-%d %H:%M" if include_date else "%H:%M"
    return timestamp.astimezone().strftime(format_text)


def _timer_has_active_session(timer: dict) -> bool:
    timer_id = timer.get("id")
    if not timer_id:
        return False

    try:
        return service.get_active_session_for_timer(timer_id) is not None
    except ValueError:
        return True


def _timer_summary(group: dict) -> str:
    timer = group.get("timer", {})
    running = " ● running" if _timer_has_active_session(timer) else ""
    return f"{timer.get('name') or '-'} ({timer.get('code') or '-'}){running}  {_format_duration(group['total_seconds'])}"


class SessionCard(Vertical):
    """One session, shown as a bordered card (title, time range, duration)."""

    DEFAULT_CSS = """
    SessionCard {
        border: round $primary-muted;
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
    }
    SessionCard.active {
        border: round $accent;
    }
    SessionCard #session-title {
        text-style: bold;
        text-align: center;
    }
    SessionCard.active #session-title {
        color: $accent;
    }
    SessionCard #session-meta {
        color: $text-muted;
        text-align: center;
    }
    """

    def __init__(self, session: dict, include_date: bool) -> None:
        super().__init__()
        self._session = session
        self._include_date = include_date
        if session.get("active"):
            self.add_class("active")

    def compose(self) -> ComposeResult:
        yield Static(id="session-title")
        yield Static(id="session-meta")

    def on_mount(self) -> None:
        self.update_session(self._session, self._include_date)

    def update_session(self, session: dict, include_date: bool) -> None:
        """Refresh this card's text in place — no remount, no flicker."""
        self._session = session
        self._include_date = include_date
        self.set_class(bool(session.get("active")), "active")

        marker = "●" if session.get("active") else "•"
        self.query_one("#session-title", Static).update(f"{marker} {session['title']}")

        started = _format_time(session["started_at"], include_date)
        stopped = "active" if session["active"] else _format_time(session["stopped_at"], include_date)
        duration = _format_duration(session["duration_seconds"])
        self.query_one("#session-meta", Static).update(f"{started} -> {stopped}    {duration}")


class MacroListScreen(ModalScreen[None]):
    """Browse, run, add, and remove switch macros."""

    DEFAULT_CSS = """
    MacroListScreen {
        align: center middle;
    }
    MacroListScreen > Vertical {
        width: 60;
        height: 20;
        border: round $accent;
        padding: 1 2;
        background: $surface;
    }
    MacroListScreen OptionList {
        height: 1fr;
    }
    MacroListScreen #macro-hint {
        color: $text-muted;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._macros: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static("Macros", id="macro-title")
            yield OptionList(id="macro-options")
            yield Static("enter run   a add   d delete   esc close", id="macro-hint")

    def on_mount(self) -> None:
        self._refresh()
        self.query_one("#macro-options", OptionList).focus()

    def key_escape(self) -> None:
        self.dismiss(None)

    def key_a(self) -> None:
        self._start_add()

    def key_d(self) -> None:
        options = self.query_one("#macro-options", OptionList)
        if not self._macros or options.highlighted is None:
            return

        macro = self._macros[options.highlighted]

        def handle(confirmed: bool) -> None:
            if confirmed:
                storage.remove_macro(macro["id"])
                self._refresh()

        self.app.push_screen(ConfirmScreen(f"Delete macro {macro['code']}?"), handle)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._run(event.index)

    def _refresh(self) -> None:
        self._macros = storage.get_macros()
        options = self.query_one("#macro-options", OptionList)
        options.clear_options()

        if not self._macros:
            options.add_option(Option("no macros yet - press a to add one", disabled=True))
            return

        for macro in self._macros:
            summary = ", ".join(service.describe_action(action) for action in macro["actions"])
            options.add_option(Option(f"{macro['code']}  {macro['name']}  [{summary}]"))

    def _run(self, index: int | None) -> None:
        if index is None or not self._macros or index >= len(self._macros):
            return

        macro = self._macros[index]
        prompt_actions = [
            (i, action)
            for i, action in enumerate(macro["actions"])
            if action.get("type") == "start" and action.get("prompt")
        ]
        overrides: dict[int, str] = {}

        def execute() -> None:
            try:
                result = service.run_macro(
                    macro["id"],
                    resolve_title=lambda i, timer, default: overrides.get(i, default),
                )
            except ValueError as error:
                self.app.notify(str(error), severity="error")
                return

            parts = []
            for item in result["results"]:
                if item["type"] == "stop" and item["result"]:
                    parts.append(f"stopped {item['timer']['name']}")
                elif item["type"] == "start":
                    parts.append(f"started {item['timer']['name']}: {item['result']['title']}")

            self.app.notify("; ".join(parts) or "macro ran (no changes)", timeout=3)
            self.dismiss(None)

        def ask(position: int) -> None:
            if position >= len(prompt_actions):
                execute()
                return

            action_index, action = prompt_actions[position]
            try:
                timer = service.find_timer(action["timer"])
            except ValueError as error:
                self.app.notify(str(error), severity="error")
                return

            default = service.get_last_session_title(timer["id"]) or ""
            recent = service.get_recent_titles(timer["id"])

            def handle(value: str | None) -> None:
                if value is None:
                    return  # cancelled -> abort the whole macro
                if value:
                    overrides[action_index] = value
                ask(position + 1)

            self.app.push_screen(
                TitlePickerScreen(recent_titles=recent, default_title=default),
                handle,
            )

        ask(0)

    def _start_add(self) -> None:
        def handle_start(code: str, name: str, stops: list[str], value: str | None) -> None:
            if value is None:
                return

            ref, _, title = value.partition(":")
            ref = ref.strip()
            if not ref:
                return

            actions = [{"type": "stop", "timer": stop} for stop in stops]
            start_action = {"type": "start", "timer": ref}
            title = title.strip()
            if title == "?":
                start_action["prompt"] = True
            elif title:
                start_action["title"] = title
            actions.append(start_action)

            try:
                storage.add_macro(code=code, name=name, actions=actions)
            except ValueError as error:
                self.app.notify(str(error), severity="error")
            self._refresh()

        def handle_stops(code: str, name: str, value: str | None) -> None:
            if value is None:
                return

            stops = [ref.strip() for ref in value.split(",") if ref.strip()]
            self.app.push_screen(
                PromptScreen("Start timer (REF, REF:Title, or REF:? to ask on run)"),
                lambda v: handle_start(code, name, stops, v),
            )

        def handle_name(code: str, value: str | None) -> None:
            if value is None:
                return

            name = value or code
            self.app.push_screen(
                PromptScreen("Stop timer refs, comma-separated (optional)"),
                lambda v: handle_stops(code, name, v),
            )

        def handle_code(value: str | None) -> None:
            if not value:
                return

            self.app.push_screen(PromptScreen("Macro name", default=value), lambda v: handle_name(value, v))

        self.app.push_screen(PromptScreen("Macro code"), handle_code)


class TimerApp(App):
    """Browse timers, review sessions, and start/stop the selected one."""

    CSS_PATH = Path(__file__).parent / "tui.tcss"
    TITLE = "ZelTimer"

    BINDINGS = [
        ("p", "shift_range(-1)", "Prev"),
        ("n", "shift_range(1)", "Next"),
        ("t", "today", "Today"),
        ("d", "set_date", "Set Date"),
        ("g", "set_range", "Set Range"),
        ("r", "refresh", "Refresh"),
        ("s", "toggle_selected", "Start/Stop"),
        ("m", "macros", "Macros"),
        ("colon", "command_palette", "Commands"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.start_date = date.today()
        self.end_date = date.today()
        self.groups: list[dict] = []
        self._timer_labels: list[Label] = []
        self._session_cards: list[SessionCard] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("", id="range-label")
        with Horizontal(id="panes"):
            with Vertical(id="timer-pane"):
                yield ListView(id="timer-list")
            with Vertical(id="session-pane"):
                yield Static("", id="session-header")
                yield VerticalScroll(id="session-list")
        yield Footer()

    def on_mount(self) -> None:
        # ansi-dark maps colors to the terminal's own ANSI palette and
        # leaves the background untouched (transparent here), instead of
        # painting Textual's truecolor theme over the terminal.
        self.theme = "ansi-dark"
        self.set_interval(1, self._tick)
        self.refresh_data(preserve_selection=False)

    def _tick(self) -> None:
        # A full clear-and-rebuild every second (the old approach) flickers
        # the whole screen and drops any mouse-hover state, since it
        # destroys and recreates every widget. Update label/card text in
        # place instead — only falls back to a full rebuild if the set of
        # timers/sessions itself changed shape (rare: only via an action).
        if not any(_timer_has_active_session(group.get("timer", {})) for group in self.groups):
            return

        single_day = self.start_date == self.end_date
        try:
            groups = service.get_status(
                date_filter=self.start_date if single_day else None,
                start_date=None if single_day else self.start_date,
                end_date=None if single_day else self.end_date,
            )
        except ValueError:
            return

        if len(groups) != len(self._timer_labels):
            self.groups = groups
            self.refresh_data(preserve_selection=True)
            return

        self.groups = groups
        for label, group in zip(self._timer_labels, self.groups):
            label.update(_timer_summary(group))

        self._tick_session_detail()

    def _tick_session_detail(self) -> None:
        if not self.groups:
            return

        list_view = self.query_one("#timer-list", ListView)
        index = min(list_view.index or 0, len(self.groups) - 1)
        group = self.groups[index]
        timer = group.get("timer", {})
        sessions = group.get("sessions", [])

        if len(sessions) != len(self._session_cards):
            self._render_session_detail()
            return

        self.query_one("#session-header", Static).update(
            f"{timer.get('name') or '-'}   code {timer.get('code') or '-'}   total {_format_duration(group['total_seconds'])}"
        )

        include_date = self.start_date != self.end_date
        for card, session in zip(self._session_cards, sessions):
            card.update_session(session, include_date)

    def refresh_data(self, preserve_selection: bool = True) -> None:
        single_day = self.start_date == self.end_date
        try:
            self.groups = service.get_status(
                date_filter=self.start_date if single_day else None,
                start_date=None if single_day else self.start_date,
                end_date=None if single_day else self.end_date,
            )
        except ValueError as error:
            self.notify(str(error), severity="error")
            return

        self.query_one("#range-label", Static).update(self._range_label())
        self._render_timer_list(preserve_selection)
        self._render_session_detail()

    def _render_timer_list(self, preserve_selection: bool) -> None:
        list_view = self.query_one("#timer-list", ListView)
        previous_index = list_view.index or 0
        list_view.clear()
        self._timer_labels = []
        for group in self.groups:
            label = Label(_timer_summary(group))
            self._timer_labels.append(label)
            list_view.append(ListItem(label))

        if self.groups:
            list_view.index = min(previous_index, len(self.groups) - 1) if preserve_selection else 0

    def _render_session_detail(self) -> None:
        header = self.query_one("#session-header", Static)
        container = self.query_one("#session-list", VerticalScroll)
        container.remove_children()
        self._session_cards = []

        if not self.groups:
            header.update("No timers to display")
            return

        list_view = self.query_one("#timer-list", ListView)
        index = min(list_view.index or 0, len(self.groups) - 1)
        group = self.groups[index]
        timer = group.get("timer", {})
        header.update(f"{timer.get('name') or '-'}   code {timer.get('code') or '-'}   total {_format_duration(group['total_seconds'])}")

        sessions = group.get("sessions", [])
        if not sessions:
            container.mount(Static("No sessions in this range"))
            return

        include_date = self.start_date != self.end_date
        for session in sessions:
            card = SessionCard(session, include_date)
            self._session_cards.append(card)
            container.mount(card)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        # Fires as the cursor moves (arrow keys or mouse), not just on
        # Enter/click — keep the detail panel in sync with the highlighted
        # timer the same way the old curses version redrew every loop.
        if event.list_view.id == "timer-list":
            self._render_session_detail()

    # --- actions -------------------------------------------------------

    def action_shift_range(self, days: int) -> None:
        delta = timedelta(days=days)
        self.start_date += delta
        self.end_date += delta
        self.refresh_data(preserve_selection=False)

    def action_today(self) -> None:
        today = date.today()
        self.start_date = today
        self.end_date = today
        self.refresh_data(preserve_selection=False)
        self.notify("showing today", timeout=2)

    def action_set_date(self) -> None:
        def handle(value: str | None) -> None:
            if value is None:
                return

            try:
                selected = date.fromisoformat(value)
            except ValueError:
                self.notify(f"invalid date: {value}", severity="error")
                return

            self.start_date = selected
            self.end_date = selected
            self.refresh_data(preserve_selection=False)

        self.push_screen(PromptScreen("Date (YYYY-MM-DD)", default=self.start_date.isoformat()), handle)

    def action_set_range(self) -> None:
        def handle_end(start: date, value: str | None) -> None:
            if value is None:
                return

            try:
                end = date.fromisoformat(value)
            except ValueError:
                self.notify(f"invalid date: {value}", severity="error")
                return

            if start > end:
                self.notify("start date cannot be after end date", severity="error")
                return

            self.start_date = start
            self.end_date = end
            self.refresh_data(preserve_selection=False)

        def handle_start(value: str | None) -> None:
            if value is None:
                return

            try:
                start = date.fromisoformat(value)
            except ValueError:
                self.notify(f"invalid date: {value}", severity="error")
                return

            self.push_screen(PromptScreen("End date", default=self.end_date.isoformat()), lambda v: handle_end(start, v))

        self.push_screen(PromptScreen("Start date", default=self.start_date.isoformat()), handle_start)

    def action_macros(self) -> None:
        self.push_screen(MacroListScreen(), lambda _: self.refresh_data(preserve_selection=True))

    def action_refresh(self) -> None:
        self.refresh_data(preserve_selection=True)
        self.notify("refreshed", timeout=1)

    def action_toggle_selected(self) -> None:
        self._toggle_selected()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self._toggle_selected()

    def _toggle_selected(self) -> None:
        if not self.groups:
            self.notify("no timers to select", severity="warning")
            return

        list_view = self.query_one("#timer-list", ListView)
        index = min(list_view.index or 0, len(self.groups) - 1)
        group = self.groups[index]
        timer = group.get("timer", {})
        timer_ref = timer.get("id")
        if not timer_ref:
            self.notify("selected timer is missing an id", severity="error")
            return

        if _timer_has_active_session(timer):
            try:
                session = service.stop_timer(timer_ref)
            except ValueError as error:
                self.notify(str(error), severity="error")
                return

            self.notify(f"stopped {timer.get('name')}: {session['title']} ({_format_duration(session['duration_seconds'])})", timeout=3)
            self.refresh_data(preserve_selection=True)
            return

        def handle(title: str | None) -> None:
            if title is None:
                return

            try:
                session = service.start_timer(timer_ref, title=title)
            except ValueError as error:
                self.notify(str(error), severity="error")
                return

            self.notify(f"started {timer.get('name')}: {session['title']}", timeout=2)
            self.start_date = date.today()
            self.end_date = date.today()
            self.refresh_data(preserve_selection=True)

        recent_titles = service.get_recent_titles(timer_ref)
        self.push_screen(
            TitlePickerScreen(recent_titles=recent_titles, default_title=timer.get("name") or ""),
            handle,
        )

    def _is_single_day(self) -> bool:
        return self.start_date == self.end_date

    def _range_label(self) -> str:
        if self._is_single_day():
            return self.start_date.isoformat()

        return f"{self.start_date.isoformat()} -> {self.end_date.isoformat()}"


if __name__ == "__main__":
    run()
