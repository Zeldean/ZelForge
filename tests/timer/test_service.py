from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from zelforge.module.timer import service, storage


def _timer(name: str = "Focus", code: str = "1") -> dict:
    return storage.add_timer(name=name, code=code)


def test_starting_an_active_timer_with_a_backdate_reuses_one_timestamp(monkeypatch):
    storage.init()
    timer = _timer()
    storage.append_log_event(
        {
            "event": "start",
            "timer_id": timer["id"],
            "title": "Earlier work",
            "created_at": "2020-01-01T00:00:00+00:00",
        }
    )
    parsed_values = iter(
        [
            "2020-01-01T21:59:59.999999+00:00",
            "2020-01-01T00:00:00+00:00",
        ]
    )
    monkeypatch.setattr(service, "parse_backdated_datetime", lambda _: next(parsed_values))

    service.start_timer(timer["id"], title="Later work", at="2020-01-01")

    stop_event, start_event = storage.read_log_events()[-2:]
    assert stop_event["created_at"] == start_event["created_at"]


def test_rejected_legacy_macro_does_not_mutate_timer_log(monkeypatch):
    storage.init()
    timer = _timer()
    service.start_timer(timer["id"])
    before = storage.read_log_events()
    invalid_macro = {
        "id": "bad-macro",
        "code": "bad",
        "name": "Bad macro",
        "actions": [
            {"type": "stop", "timer": timer["id"]},
            {"type": "start", "timer": "missing"},
        ],
    }
    monkeypatch.setattr(storage, "get_macros", lambda: [invalid_macro])

    with pytest.raises(ValueError, match="Unknown timer: missing"):
        service.run_macro("bad")

    assert storage.read_log_events() == before


def test_new_macros_follow_record_metadata_convention():
    timer = _timer()
    macro = storage.add_macro(
        code="lunch",
        name="Lunch",
        actions=[{"type": "start", "timer": timer["id"]}],
    )

    assert macro["schema_version"] == 1
    assert macro["created_at"]
    assert macro["updated_at"] == macro["created_at"]


def test_start_rejects_a_future_backdate(monkeypatch):
    storage.init()
    timer = _timer()
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    monkeypatch.setattr(service, "parse_backdated_datetime", lambda _: future)

    with pytest.raises(ValueError, match="cannot be in the future"):
        service.start_timer(timer["id"], at="2099-01-01")

    assert storage.read_log_events() == []


def test_switch_rejects_an_unknown_destination_without_stopping_source():
    storage.init()
    timer = _timer()
    service.start_timer(timer["id"])
    before = storage.read_log_events()

    with pytest.raises(ValueError, match="Unknown timer: missing"):
        service.switch_timer(timer["id"], "missing")

    assert storage.read_log_events() == before


def test_timer_storage_lazily_initializes_after_core_setup():
    timer = storage.add_timer(name="Focus", code="1")
    session = storage.add_session(timer["id"], "Work")

    assert storage.get_timers() == [timer]
    assert storage.get_sessions() == [session]
