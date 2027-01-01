# Media Module

Command: `zelmedia` — manages a local media library with plan-first intake
for unsorted media, and a layered, TMDB-verified renamer for movies, shows,
and anime.

Layer 1 renames offline using local heuristics (zero network). Layer 2 queries
TMDB with generated title/year candidates and applies the best **verified**
match — never just the first hit. Every rename writes a metadata record to
`movies.json` / `series.json`.

## Domains

Movies, Shows, and Anime are explicit, separately configured libraries —
Anime is never a flag on generic series logic. Movies default to a flat
library root (`Movies/Title_(Year).ext`, no per-movie folder). Shows and
Anime each get their own destination root and the same episodic
`Series/Season_XX/Series_SxxExx.ext` layout. A locally labelled OVA/OAD/special
inside a numbered season is only promoted when its number exists in the matched
TMDB season-0 episode list; it then routes to the sibling
`Series/Specials/Series_S00Exx.ext` Jellyfin layout. Unconfirmed special labels
remain in their original season folder.

## Commands

```bash
zelmedia init [DIR] --api-key <TMDB_V3_KEY>
zelmedia status
zelmedia movies rename [--dry-run] [--offline] [--refresh] [--yes]
zelmedia movies list|show REF|enrich|notes|links
zelmedia shows rename [--dry-run] [--offline] [--fix-structure] [--yes]
zelmedia anime rename [--dry-run] [--offline] [--fix-structure] [--yes]
zelmedia series list|show REF|enrich   # shared store for shows + anime

zelmedia intake plan [--path PATH] --dry-run --out PLAN.json [--overwrite]
zelmedia intake plan skip PLAN.json SELECTOR...
zelmedia intake flag PLAN.json SELECTOR...
zelmedia intake apply PLAN.json [--dry-run]
zelmedia intake prune [--path PATH] [--dry-run] [--yes] [--include-libraries]
```

`--offline` needs no API key (local cleanup only). All renames show a plan and
confirm before touching disk; `--dry-run` never touches disk.

## Plan-first unsorted intake

`zelmedia intake plan` inspects one unsorted input root (`media.input` by
default; `--path` overrides only that invocation) and writes a durable JSON
plan — it never touches disk beyond the output file. Each incoming video is
classified movie vs episodic, then resolved through TMDB to a canonical
title/id. For episodic items, the incoming verified TMDB id is looked up in
the persisted media-records store first: an existing Anime title routes to
Anime, an existing Show title routes to Shows, before any Anime-vs-Shows
heuristic runs. Unknown or low-confidence items are left in place and marked
`needs_review` with `selected: false` — they are reported, never auto-moved.

Every plan item records its source, destination, classification, confidence,
validation state, and a `selected` flag. `intake plan` refuses to replace an
existing plan unless `--overwrite` is explicit; its requested `--out` plan is
the only intentional write during plan generation. `intake plan skip PLAN.json
SELECTOR...` deselects items by index or source substring without touching
media files. `intake apply PLAN.json` resolves and preflights every selected
source/destination before moving the first file (including duplicate-target
checks), then revalidates immediately before each move. Sources must resolve
inside the plan input root and destinations must resolve inside their configured
library roots; path traversal and symlink escapes are rejected.

Existing-placement precedence also bridges the legacy `movies.json` /
`series.json` stores: a title already verified and placed by `movies
rename`, `shows rename`, or `anime rename` wins the same way a
`media_records.json` entry would, with no backfill step required. Placement
identity is `(media_type, tmdb_id)` — movie and TV TMDB ids are separate
namespaces, so same-number movie/TV IDs never collide. Series records written
before `library_kind` existed default to `"shows"`.

`intake flag PLAN.json SELECTOR...` is a separate, deliberate action — never
run by `plan` or `apply` on their own — that moves specific flagged items
into `media.needs_review` and deselects them in the saved plan.

`intake prune` cleans up `media.input`: every non-video file is deleted
(video files and any file named `README`, any extension/case, are never
touched), then folders left empty by those deletions are removed, including
folders nested inside other now-empty folders — the input root itself is
never removed. `--path` may narrow the scope to a subfolder but it must
resolve inside the configured `media.input` root; anything outside it is
refused. It defaults to a dry-run preview; `--yes` is required to actually
delete, and an explicit `--dry-run` always wins even alongside `--yes`.
`--include-libraries` additionally removes empty nested folders under the
Movies/Shows/Anime library roots — files there (including every video) are
never touched, and each library root itself is preserved even when empty.
Every deleted file and removed folder is reported.

## API key

`TMDB_API_KEY` env var, or `media.tmdb_api_key` in config (set via
`zelmedia init --api-key`). Never printed in full.

## Storage

`~/.local/state/zelforge/media/{movies,series,media_records}.json` (respects
`ZEL_STATE_DIR`). Default library layout:
`~/Media/vid/{Input,Movies,Shows,Anime,Needs_Review}`.
