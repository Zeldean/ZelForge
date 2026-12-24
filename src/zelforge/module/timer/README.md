# Timer Module

Tracks time spent on named activities (coding, writing, admin, study, chores).
Active work writes to a live log; closed sessions are later saved to JSON.

## Commands

```bash
zeltimer add coding --code code
zeltimer start code
zeltimer stop code
zeltimer status [code] [--date YYYY-MM-DD] [--start-date ... --end-date ...]
zeltimer sessions [code] [--from ... --to ...]
zeltimer save
zeltimer switch FROM TO [--title X]
zeltimer macro add|list|run|remove ...
zeltimer titles code
zeltimer          # opens the Textual TUI
```

`--datetime` on `start`/`stop` backdates an event. `switch` is a one-off
stop+start; macros are named, reusable stop/start sequences (good for cron /
`/schedule`).

## TUI

`zeltimer` with no subcommand opens a Textual TUI: timer list + session cards,
live-ticking active session, day/range browsing, macro management.

```text
up/down select | enter/s start-stop | p/n prev/next day | t today
d set date | g set range | r refresh | m macros | : palette | q quit
```
