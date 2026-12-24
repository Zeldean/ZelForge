from __future__ import annotations

import re
from pathlib import Path

from . import models
from .models import FilenameAnalysis


# Word separators inside a scene name. Hyphens are deliberately excluded so that
# hyphenated titles like ``Spider-Man`` survive tokenisation intact.
_SPLIT = re.compile(r"[._ ]+")
# A looser splitter used only for noise detection -- it also breaks on hyphens
# and brackets so a token buried in ``[1080p]`` still counts.
_SPLIT_LOOSE = re.compile(r"[.\-_ \[\]{}()]+")
_STRIP_GROUPS = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\([^)]*\)")
_PAREN_YEAR = re.compile(r"\((?P<year>(?:19|20)\d{2})\)")
_NUMERIC = re.compile(r"\d+")


def is_ready(stem: str) -> bool:
    """Return whether ``stem`` is already the canonical ``Title_(YYYY)`` form.

    The title portion must be free of *hard* scene-noise tokens (resolution,
    source, codec, audio); ``The_Matrix_1080p_(1999)`` matches the pattern shape
    but is *not* ready. Soft tags are not disqualifying here -- a real title can
    legitimately contain a word like "English" or "Extended".
    """
    match = models.MOVIE_READY_PATTERN.fullmatch(stem)
    if not match:
        return False

    parts = [part for part in _SPLIT.split(match.group("title")) if part]
    return not any(_is_hard_noise(part) for part in parts)


def analyze(path: Path) -> FilenameAnalysis:
    """Parse one movie filename into a :class:`FilenameAnalysis`.

    Deterministic and pure given the filename: no disk access, no config reads.
    """
    suffix = path.suffix
    raw_stem = path.stem
    notes: list[str] = []
    ready = is_ready(raw_stem)

    paren_match = _PAREN_YEAR.search(raw_stem)
    year_in_parens = int(paren_match.group("year")) if paren_match else None

    work = _STRIP_GROUPS.sub(" ", raw_stem)
    work = models.ILLEGAL_CHARS.sub("", work)
    raw_tokens = [token for token in _SPLIT.split(work) if token]

    year_tokens = [
        int(token) for token in raw_tokens if models.YEAR_TOKEN_PATTERN.fullmatch(token)
    ]

    low_confidence = False
    if year_in_parens is not None:
        offline_year: int | None = year_in_parens
    elif len(year_tokens) == 1:
        offline_year = year_tokens[0]
    elif len(year_tokens) > 1:
        offline_year = year_tokens[-1]
        low_confidence = True
        notes.append(f"multiple year tokens {year_tokens}; picked last ({offline_year})")
    else:
        offline_year = None
        low_confidence = True
        notes.append("no year token found")

    # Title region = tokens before the FIRST of: the chosen bare year token, or
    # the first hard-noise token.
    cut = len(raw_tokens)
    for index, token in enumerate(raw_tokens):
        is_year_shaped = bool(models.YEAR_TOKEN_PATTERN.fullmatch(token))
        if (
            offline_year is not None
            and is_year_shaped
            and int(token) == offline_year
        ):
            cut = index
            break
        if token.lower() in models.NOISE_HARD:
            cut = index
            break
    region = raw_tokens[:cut]

    title_tokens: list[str] = []
    for token in region:
        if _is_noise(token):
            continue
        if (
            _NUMERIC.fullmatch(token)
            and offline_year is not None
            and int(token) == offline_year
        ):
            continue
        title_tokens.append(token)

    # Soft-noise words can legitimately be part of a real title (e.g. the film
    # "Matinee"). If stripping them emptied the title, fall back to the region
    # with only hard noise and the chosen year removed.
    if not title_tokens and region:
        title_tokens = [
            token
            for token in region
            if token.lower() not in models.NOISE_HARD
            and not (
                _NUMERIC.fullmatch(token)
                and offline_year is not None
                and int(token) == offline_year
            )
        ]
        if title_tokens:
            low_confidence = True
            notes.append("title recovered from soft-noise-only tokens")

    if ready:
        match = models.MOVIE_READY_PATTERN.fullmatch(raw_stem)
        assert match is not None
        offline_title = match.group("title").replace("_", " ").strip()
        offline_year = int(match.group("year"))
        year_in_parens = offline_year
        title_tokens = [part for part in _SPLIT.split(offline_title) if part]
        low_confidence = False
        notes = []
    else:
        offline_title = " ".join(title_tokens)

    if len("".join(title_tokens)) < 2:
        low_confidence = True

    loose_tokens = [
        token for token in _SPLIT_LOOSE.split(models.ILLEGAL_CHARS.sub("", raw_stem)) if token
    ]
    noise_present = any(_is_hard_noise(token) for token in loose_tokens)

    is_close_enough = (
        not ready
        and bool(title_tokens)
        and offline_year is not None
        and not noise_present
    )

    return FilenameAnalysis(
        original=path,
        suffix=suffix,
        is_ready=ready,
        is_close_enough=is_close_enough,
        title_tokens=title_tokens,
        offline_title=offline_title,
        offline_year=offline_year,
        year_tokens=year_tokens,
        year_in_parens=year_in_parens,
        low_confidence=low_confidence,
        notes=notes,
    )


def reformat_close_enough(path: Path, analysis: FilenameAnalysis) -> Path:
    """Return the canonical path for a close-enough name. No lookup involved."""
    return path.with_name(
        models.build_movie_filename(
            analysis.offline_title, analysis.offline_year, analysis.suffix
        )
    )


def clean_offline(path: Path, analysis: FilenameAnalysis | None = None) -> Path | None:
    """Return the best offline rename target for ``path``, or ``None``.

    ``None`` means "nothing safe to do offline": the name is already ready, has no
    recoverable title, or the computed name equals the current one.
    """
    analysis = analysis or analyze(path)
    if analysis.is_ready:
        return None
    if not analysis.offline_title:
        return None

    if analysis.offline_year is not None:
        target = path.with_name(
            models.build_movie_filename(
                analysis.offline_title, analysis.offline_year, analysis.suffix
            )
        )
    else:
        target = path.with_name(
            models.clean_name_part(analysis.offline_title) + analysis.suffix
        )

    if target.name == path.name:
        return None
    return target


def _is_hard_noise(token: str) -> bool:
    """A resolution / source / codec / audio tag -- never part of a real title."""
    return token.lower() in models.NOISE_HARD


def _is_noise(token: str) -> bool:
    lowered = token.lower()
    return lowered in models.NOISE_HARD or lowered in models.NOISE_SOFT
