# Media Module

Command: `zelmedia` — manages a local media library and a layered,
TMDB-verified renamer for movies and TV series.

Layer 1 renames offline using local heuristics (zero network). Layer 2 queries
TMDB with generated title/year candidates and applies the best **verified**
match — never just the first hit. Every rename writes a metadata record to
`movies.json` / `series.json`.

## Commands

```bash
zelmedia init [DIR] --api-key <TMDB_V3_KEY>
zelmedia status
zelmedia movies rename [--dry-run] [--offline] [--refresh] [--yes]
zelmedia movies list|show REF|enrich|notes|links
zelmedia series rename [--dry-run] [--offline] [--fix-structure] [--yes]
zelmedia series list|show REF|enrich
```

`--offline` needs no API key (local cleanup only). All renames show a plan and
confirm before touching disk; `--dry-run` never touches disk.

## API key

`TMDB_API_KEY` env var, or `media.tmdb_api_key` in config (set via
`zelmedia init --api-key`). Never printed in full.

## Storage

`~/.local/state/zelforge/media/{movies,series}.json` (respects
`ZEL_STATE_DIR`). Default library layout: `~/Media/{aud,doc,img,vid/{Movies,Shows}}`.
