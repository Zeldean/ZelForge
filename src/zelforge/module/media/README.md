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
| `zelmedia series rename [-p PATH] [--dry-run] [--refresh] [--offline] [--fix-structure] [--yes]` | Rename series: folder structure + TMDB-verified name (see below). |
| `zelmedia series list` | List stored series records. |
| `zelmedia series show REF [--json]` | Full stored series record. |
| `zelmedia series enrich [-p PATH] [--refresh]` | Fill TMDB data for offline / unverified series. |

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

The series renamer is also two-layered:

1. **Layer 1 — offline structure.** One series folder is analysed: parsed name,
   year hint, `Season_XX` map, and the `SxxExx` numbers of every episode file
   (ranges like `S01E05-E06` kept). Season folders are normalised to
   `Season_XX`; with `--fix-structure`, root-level episodes are moved into their
   `Season_XX` folder.
2. **Layer 2 — TMDB-verified name.** Ordered *name* (+ optional year) candidates
   are queried against `/search/tv` and the **best verified** hit wins (soft
   year gate — a wrong year penalises, never rejects, because series folders
   rarely carry one). Its canonical name becomes both the series folder name and
   the episode-file base name.

Expected structure:

```text
Shows/Series_Name/Season_01/Series_Name_S01E01.ext
Shows/Series_Name/Season_01/Series_Name_S01E05-E06.ext   # multi-episode file
```

What TMDB does **not** do:

- **Never renumbers or drops an episode.** `SxxExx` comes only from the
  filename; aired / DVD / absolute ordering (esp. anime) makes anything else
  unsafe. A file whose season/episode TMDB disagrees with is still renamed to
  `<Series_Name>_SxxExx.ext`, not dropped.
- **No episode titles in filenames.**
- **No year in the series folder name** (`Series_Name/`, not `Series_Name (2008)/`).
  The first-air year is a matching signal and is stored in the record.

Like movies, the run is two-phase: **plan** (disk untouched) → confirm the
planned `source -> target` list (`Rename N file(s)?`) → **apply** (folder rename
first, then season folders, then `--fix-structure` moves, then episode files,
recomputing child paths after each parent rename). `--yes`, `--dry-run`, or a
non-interactive stdin skip the prompt.

Flags (`zelmedia series rename`):

- `--path` / `-p` — Shows folder (default `media.shows`).
- `--offline` — Layer 1 only, no network, works with no API key. Writes a thin
  `verified: false` record.
- `--refresh` — re-query TMDB even for series already verified in `series.json`.
- `--fix-structure` — move root-level episodes into `Season_XX` folders.
- `--yes` / `-y` — apply without confirming.
- no key & not `--offline` → offline behaviour plus a MISSING-key banner.

Every run writes a record to `series.json`
(`~/.local/state/zelforge/media/series.json`, respects `ZEL_STATE_DIR`) mirroring
`movies.json`. A verified match also stores `parse_tv_details` fields plus one
`parse_tv_season` per season **on disk** (`local.seasons_on_disk`):

```jsonc
{
  "id": "<uuid>",
  "path": "/abs/Shows/Breaking_Bad",
  "source_name": "Breaking Bad (2008) [1080p]",
  "current_name": "Breaking_Bad",
  "renamed_from": "Breaking Bad (2008) [1080p]",
  "title": "Breaking Bad", "year": 2008,
  "tmdb_id": 1396, "imdb_id": "tt0903747", "tvdb_id": 81189,
  "status": "Ended", "genres": ["Drama", "Crime"], "networks": ["AMC"],
  "creators": ["Vince Gilligan"],
  "number_of_seasons": 5, "number_of_episodes": 62,
  "seasons": [{ "season_number": 1, "episodes": [ ... ] }],
  "match": { "query": "Breaking Bad", "year_query": 2008, "score": 0.99,
             "method": "tmdb", "verified": true },
  "local": { "seasons_on_disk": [1], "episode_files": 7 },
  "created_at": "...", "updated_at": "..."
}
```

Other commands:

- `zelmedia series list` — `title  year  path` per stored series.
- `zelmedia series show REF [--json]` — full block; `REF` = title substring,
  `tmdb_id`, or path.
- `zelmedia series enrich [-p PATH] [--refresh]` — fill TMDB data for offline /
  unverified series records.

## Layers (source map)

| File | Responsibility |
| --- | --- |
| `naming.py` | Movie Layer 1 — offline analysis, ready / close-enough / clean. |
| `candidates.py` | Movie Layer 2a — title × year candidate generation. |
| `tmdb.py` | Layer 2b — stdlib TMDB v3 client + API-key handling (movies + TV). |
| `matching.py` | Movie Layer 2c — scoring / verification of TMDB results. |
| `series_naming.py` | Series Layer 1 — folder analysis, season/episode parsing, offline base name. |
| `series_candidates.py` | Series Layer 2a — ordered series name (+ year) candidates. |
| `series_matching.py` | Series Layer 2c — `score_series_result` / `evaluate_series`, soft year gate. |
| `service.py` | Orchestration: movie + series rename pipelines, status, init, enrich. |
| `storage.py` | `movies.json` + `series.json` CRUD + `media/` state paths. |
| `cli.py` | Typer commands + status rendering. |
