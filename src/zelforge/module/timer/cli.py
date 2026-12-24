from __future__ import annotations

import sys
from datetime import datetime

import typer

from zelforge.module.timer import service
from zelforge.module.timer import storage


app = typer.Typer(help="Timer commands.")
cli = app

macro_app = typer.Typer(help="Switch macros: named sequences of stop/start actions.")
app.add_typer(macro_app, name="macro")


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Track named timers and work sessions. Bare command opens the TUI."""
    if ctx.invoked_subcommand is None:
        from .tui import run

        run()

@app.command()
def init() -> None:
    """Create timer storage files."""
    result = storage.init()
    typer.echo(result["status"])


@app.command()
def add(
    name: str,
    code: str | None = typer.Option(None, help="Short user-facing timer code."),
    description: str = typer.Option("", help="Timer description."),
    domain: str = typer.Option("", help="Timer domain."),
    archived: bool = typer.Option(False, help="Create the timer as archived."),
) -> None:
    """Create a new timer."""
    timer = storage.add_timer(
        name=name,
        code=code,
        description=description,
        domain=domain,
        archived=archived,
    )

    typer.echo(f"created timer {timer['code'] or timer['id']}: {timer['name']}")


@app.command("list")
def list_timers(show_archived: bool = typer.Option(False, "--archived")) -> None:
    """List timers."""
    timers = storage.get_timers()

    for timer in timers:
        if timer.get("archived") and not show_archived:
            continue

        code = timer.get("code") or "-"
        archived = " archived" if timer.get("archived") else ""
        typer.echo(f"{code}  {timer['name']}  {timer['id']}{archived}")


@app.command()
def start(
    timer_ref: str,
    title: str | None = typer.Option(None, help="Session title."),
    at: str | None = typer.Option(
        None,
        "--datetime",
        help=(
            "Backdate this start to a local datetime instead of now. Accepts "
            "YYYY-MM-DD, YYYY-MM-DDTHH, YYYY-MM-DDTHH:MM, or YYYY-MM-DDTHH:MM:SS; "
            "any component finer than what you give (seconds, minutes, hour) "
            "is randomised."
        ),
    ),
) -> None:
    """Start a new timer session in the live log."""
    try:
        session = service.start_timer(timer_ref, title=title, at=at)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(f"started {session['timer']['name']}: {session['title']}")


@app.command()
def pause() -> None:
    """Pause the active session."""
    typer.echo("pause is planned, but service logic is not implemented yet")


@app.command()
def resume() -> None:
    """Resume the last timer as a new session."""
    typer.echo("resume is planned, but service logic is not implemented yet")


@app.command()
def stop(
    timer_ref: str,
    at: str | None = typer.Option(
        None,
        "--datetime",
        help="Backdate this stop to a local datetime instead of now (same rules as `start --datetime`).",
    ),
) -> None:
    """Stop a timer's active session in the live log."""
    try:
        session = service.stop_timer(timer_ref, at=at)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(
        f"stopped {session['timer']['name']}: "
        f"{session['title']} ({session['duration_seconds']}s)"
    )


@app.command()
def switch(
    from_timer: str = typer.Argument(..., metavar="FROM"),
    to_timer: str = typer.Argument(..., metavar="TO"),
    title: str | None = typer.Option(None, "--title", help="Session title for the started timer."),
) -> None:
    """Stop FROM (if running) and start TO. e.g. zeltimer switch 10 1 --title Lunch"""
    try:
        result = service.switch_timer(from_timer, to_timer, title=title)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if result["stopped"]:
        typer.echo(f"stopped {result['stopped']['timer']['name']}")

    typer.echo(f"started {result['started']['timer']['name']}: {result['started']['title']}")


@app.command()
def titles(
    timer_ref: str,
    limit: int = typer.Option(8, "--limit", help="Maximum titles to show."),
) -> None:
    """List a timer's past session titles, most used/most recent first."""
    try:
        values = service.get_recent_titles(timer_ref, limit=limit)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    for title in values:
        typer.echo(title)


@macro_app.command("add")
def macro_add(
    code: str,
    stop: list[str] = typer.Option([], "--stop", help="Timer ref to stop (repeatable)."),
    start: list[str] = typer.Option(
        [],
        "--start",
        help="Timer ref to start (repeatable). REF:Title sets a fixed title; "
        "REF:? asks at run time, defaulting to the timer's last session title.",
    ),
    name: str | None = typer.Option(None, "--name", help="Macro display name (defaults to code)."),
) -> None:
    """Create a macro. e.g. zeltimer macro add lunch --stop 10 --start 1:Lunch

    Use REF:? for a start whose title you pick when the macro runs, e.g.
    zeltimer macro add eol --stop 1 --start 10:?
    """
    actions = _parse_macro_actions(stop, start)
    try:
        macro = storage.add_macro(code=code, name=name or code, actions=actions)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(f"created macro {macro['code']}: {macro['name']}")


@macro_app.command("list")
def macro_list() -> None:
    """List macros."""
    macros = storage.get_macros()
    if not macros:
        typer.echo("no macros")
        return

    for macro in macros:
        summary = ", ".join(service.describe_action(action) for action in macro["actions"])
        typer.echo(f"{macro['code']}  {macro['name']}  [{summary}]")


@macro_app.command("remove")
def macro_remove(macro_ref: str) -> None:
    """Remove a macro by code or id."""
    try:
        macro = service.find_macro(macro_ref)
        storage.remove_macro(macro["id"])
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(f"removed macro {macro['code']}")


@macro_app.command("run")
def macro_run(macro_ref: str) -> None:
    """Run a macro's stop/start actions."""

    def resolve_title(index: int, timer: dict, default: str | None) -> str | None:
        # A prompted start in a non-interactive run (cron, /schedule) just
        # takes the default (the timer's last session title).
        if not sys.stdin.isatty():
            return None

        return typer.prompt(f"{timer['name']} title", default=default or "")

    try:
        result = service.run_macro(macro_ref, resolve_title=resolve_title)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    for item in result["results"]:
        if item["type"] == "stop" and item["result"]:
            typer.echo(f"stopped {item['timer']['name']}")
        elif item["type"] == "start":
            typer.echo(f"started {item['timer']['name']}: {item['result']['title']}")


def _parse_macro_actions(stop_refs: list[str], start_specs: list[str]) -> list[dict]:
    """Build a macro's action list: all stops first, then all starts, in the
    order given. A start spec may be REF, REF:Title, or REF:? (ask at run
    time, defaulting to the timer's last session title)."""
    actions = [{"type": "stop", "timer": ref} for ref in stop_refs]

    for spec in start_specs:
        ref, _, title = spec.partition(":")
        action = {"type": "start", "timer": ref.strip()}
        title = title.strip()
        if title == "?":
            action["prompt"] = True
        elif title:
            action["title"] = title

        actions.append(action)

    return actions


@app.command()
def save() -> None:
    """Save old closed log sessions into permanent storage."""
    try:
        result = service.save_closed_sessions()
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(
        f"saved {result['saved']} sessions; "
        f"skipped {result.get('skipped_invalid', 0)} invalid sessions; "
        f"removed {result.get('removed_events', 0)} log events; "
        f"{result['remaining_events']} log events remain"
    )


@app.command()
def status(
    timer_refs: list[str] = typer.Argument(None),
    date: str | None = typer.Option(
        None,
        "--date",
        help="Show one local date, formatted YYYY-MM-DD.",
    ),
    start_date: str | None = typer.Option(
        None,
        "--start-date",
        help="Start local date for an inclusive range.",
    ),
    end_date: str | None = typer.Option(
        None,
        "--end-date",
        help="End local date for an inclusive range.",
    ),
) -> None:
    """Show timer sessions and totals for a local date or range."""
    try:
        groups = service.get_status(
            timer_refs=timer_refs,
            date_filter=date,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if not groups:
        typer.echo("no timers to display")
        return

    include_date = _should_include_date(date, start_date, end_date)
    stop_width = 16 if include_date else 6
    for group in groups:
        timer = group.get("timer", {})
        code = timer.get("code") or "-"
        name = timer.get("name") or "-"
        typer.echo(f"{name} ({code})")

        title_width = max([len(session["title"]) for session in group["sessions"]] + [5])
        for session in group["sessions"]:
            started = _format_time(session["started_at"], include_date=include_date)
            stopped = (
                "active"
                if session["active"]
                else _format_time(session["stopped_at"], include_date=include_date)
            )
            duration = _format_duration(session["duration_seconds"])
            typer.echo(
                f"├── {session['title']:<{title_width}}  "
                f"{started} -> {stopped:<{stop_width}}  {duration}"
            )

        typer.echo(
            f"└── {'TOTAL':<{title_width}}  "
            f"{'':>{len(started) if group['sessions'] else 5}}    "
            f"{'':<{stop_width}}  {_format_duration(group['total_seconds'])}"
        )


@app.command()
def sessions(timer_ref: str | None = typer.Argument(None)) -> None:
    """List timer sessions."""
    timer_id = _find_timer(timer_ref)["id"] if timer_ref else None

    for session in storage.get_sessions():
        if timer_id and session.get("timer_id") != timer_id:
            continue

        stopped_at = session.get("stopped_at") or "active"
        typer.echo(
            f"{session['started_at']} -> {stopped_at}  "
            f"{session['title']}  {session['timer_id']}"
        )


def _find_timer(timer_ref: str) -> dict:
    """Find a timer by UUID id or short code."""
    try:
        return service.find_timer(timer_ref)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error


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


def _should_include_date(
    date: str | None,
    start_date: str | None,
    end_date: str | None,
) -> bool:
    if date:
        return False

    if not start_date and not end_date:
        return False

    return (start_date or end_date) != (end_date or start_date)


if __name__ == "__main__":
    cli()
