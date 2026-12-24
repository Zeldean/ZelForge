"""Media module: video library scanning, movie renaming, and TMDB enrichment.

The movie renamer works in two layers:

1. ``naming`` -- offline, zero-network heuristics. Detect names that are already
   ``Title_(YYYY).ext`` (or trivially reformattable) and clean noisy scene names
   as well as local rules allow.
2. ``candidates`` + ``tmdb`` + ``matching`` -- generate title/year candidates for
   names Layer 1 cannot finish, query TMDB, and pick the best *verified* match.
"""
