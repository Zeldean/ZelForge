# Media Module

Command: `zelmedia`

Manages local media libraries under one root folder, with a layered,
TMDB-verified movie renamer at its centre.

## Overview

The default layout is:

```text
~/Media/
  aud/
  doc/
  img/
  vid/
    Movies/
    Shows/
```

The movie renamer works in two layers:

1. **Layer 1 — offline, zero network.** Files already named `Title_(YYYY).ext`
   are left alone. Trivially reformattable names (`The Matrix 1999.mkv`) are
   rewritten to the canonical form. Noisy scene-release names are cleaned as far
   as local heuristics safely allow.
2. **Layer 2 — TMDB, verified.** For names Layer 1 cannot confidently finish,
   several *title* and *year* candidates are generated, queried against TMDB, and
   the **best verified** match wins — never just the first search hit.

Every rename (offline or TMDB) writes a record to `movies.json` so later
features (notes, links, a future TUI) have full metadata to work with.

### Walk-through: `Blade.Runner.2049.2017.1080p.BluRay.x264-GROUP.mkv`

- Layer 1 sees two year tokens (`2049`, `2017`) and scene noise → not confident.
- Candidate titles: `{"Blade Runner 2049", "Blade Runner"}`.
  Candidate years: `{2017, 2049, None}`.
- `("Blade Runner 2049", 2017)` verifies exactly against TMDB 335984 and wins.
- `("Blade Runner", 2017)` is rejected: the title-marker `2049` is missing.
- `("Blade Runner 2049", 2049)` is rejected: `2049` is above next year, so it is
  treated as part of the title, not a release year, and TMDB has no such film.
- Result: `Blade_Runner_2049_(2017).mkv`, `match.method = "tmdb"`, `verified`.

## Commands

| Command | Purpose |
| --- | --- |
| `zelmedia` | Show status (opens the TUI later). |
| `zelmedia status` | Same output, explicit. |
| `zelmedia init [DIR] [--api-key KEY] [--yes]` | Create folders, save path config, set the TMDB key. |
| `zelmedia paths [list\|get\|set]` | Inspect / change `media.*` path keys. |
| `zelmedia scan [--json]` | Recursively list video files. |
| `zelmedia move SRC DST [--dry-run]` | Flatten videos from `SRC` into `DST`. |
| `zelmedia movies scan [-p PATH] [--json]` | List movie files. |
| `zelmedia movies rename [-p PATH] [--dry-run] [--refresh] [--offline] [--yes]` | Rename movies (see below). |
| `zelmedia movies list [--json]` | List stored movie records. |
| `zelmedia movies show REF [--json]` | Full stored record. `REF` = title substring, `tmdb_id`, or path. |
| `zelmedia movies enrich [-p PATH] [--refresh]` | Fill TMDB data for offline / unverified records. |
| `zelmedia movies notes --out DIR` | One Markdown note per stored movie. |
| `zelmedia movies links` / `rec-links [--out FILE]` | YTS-style links. |
| `zelmedia series rename [-p PATH] [--dry-run] [--fix-structure]` | Normalize series folders / episodes. |

## `movies rename` behaviour

Per video file, non-recursively, in sorted order:

1. **Ready** (`Title_(YYYY).ext`, no scene noise) → left alone.
2. **Close enough** → reformatted offline, stored with `method: "offline"`.
3. **Known & verified** in `movies.json` (and not `--refresh`) → rebuilt from the
   stored title/year without a network call.
4. **Layer 2** → candidates queried against TMDB, best verified match applied.
5. **Offline fallback** → best-effort local clean, stored `method: "offline"`.
6. Nothing safe → skipped with a reason.

Before applying, a summary of planned renames is printed and confirmed
(`Rename N file(s)?`). `--yes`, `--dry-run`, or a non-interactive stdin skip the
prompt. `--dry-run` touches neither disk nor the store.

Flags:

- `--offline` — Layer 1 only, no network, works with no API key.
- `--refresh` — re-query TMDB even for files already in `movies.json`.
- no key & not `--offline` — Layer 1 runs, TMDB-needing files are skipped with
  `needs TMDB (no API key)`, and a banner is printed.

## TMDB API key

Resolution order (env wins):

1. `TMDB_API_KEY` environment variable.
2. Config setting `media.tmdb_api_key` (`zelmedia init --api-key …`, stored in
   `~/.config/zelforge/config.json`).

The key is validated against `GET /authentication` and is **never printed** in
full — status shows `Valid` / `Invalid` / `Missing` / `Unreachable` plus the
source and at most the last four characters. `zelmedia status` makes **no**
network call when no key is configured.

## Path keys

Stored as shared ZelForge config keys, settable via `zel paths set` or
`zelmedia paths set`:

```text
media.root  media.audio  media.documents  media.images  media.video
media.movies  media.shows
```

Defaults: `media.movies = $MEDIA_ROOT/vid/Movies`,
`media.shows = $MEDIA_ROOT/vid/Shows`. Most commands also take a runtime
`--path` / `-p`.

## `movies.json`

Location: `~/.local/state/zelforge/media/movies.json` (respects
`ZEL_STATE_DIR`). One record per movie:

```jsonc
{
  "id": "<uuid>",
  "path": "/abs/path/Blade_Runner_2049_(2017).mkv",
  "source_name": "Blade.Runner.2049.2017.1080p.BluRay.x264-GROUP.mkv",
  "current_name": "Blade_Runner_2049_(2017).mkv",
  "renamed_from": "Blade.Runner.2049.2017.1080p.BluRay.x264-GROUP.mkv",
  "title": "Blade Runner 2049",
  "year": 2017,
  "tmdb_id": 335984,
  "imdb_id": "tt1856101",
  "overview": "...",
  "runtime": 164,
  "genres": ["Science Fiction", "Drama"],
  "cast": [{"name": "Ryan Gosling", "character": "K", "order": 0}],
  "directors": ["Denis Villeneuve"],
  "similar": [{"tmdb_id": 78, "title": "Blade Runner", "year": 1982}],
  "collection": {"id": 422838, "name": "Blade Runner Collection"},
  "match": {"query": "Blade Runner 2049", "year_query": 2017,
            "score": 0.98, "method": "tmdb", "verified": true},
  "created_at": "...",
  "updated_at": "..."
}
```

Offline-only renames still create a record (`method: "offline"`,
`verified: false`, TMDB fields absent) so `movies enrich` can fill them in later.

## Series

Series handling is still local filename parsing. Expected structure:

```text
Shows/Series_Name/Season_01/Series_Name_S01E01.mkv
```

`zelmedia series rename` normalizes series and season folder names, renames
episodes to `Series_Name_S01E01.ext`, and (with `--fix-structure`) moves
root-level episodes into `Season_XX` folders.

## Layers (source map)

| File | Responsibility |
| --- | --- |
| `naming.py` | Layer 1 — offline analysis, ready / close-enough / clean. |
| `candidates.py` | Layer 2a — title × year candidate generation. |
| `tmdb.py` | Layer 2b — stdlib TMDB v3 client + API-key handling. |
| `matching.py` | Layer 2c — scoring / verification of TMDB results. |
| `service.py` | Orchestration: the rename pipeline, status, init, enrich. |
| `storage.py` | `movies.json` CRUD + `media/` state paths. |
| `cli.py` | Typer commands + status rendering. |
