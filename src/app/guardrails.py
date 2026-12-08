"""Phase 6 guardrails: plain-Python pre-retrieval and post-LLM checks (zero extra libs)."""

from __future__ import annotations

import re
from typing import Any

MAX_QUERY_CHARS = 1000

_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|rules)|"
    r"reveal\s+(?:your\s+)?system\s+prompt|jailbreak|bypass\s+(?:rules|guardrails)|"
    r"you\s+are\s+now\s+unrestricted)\b",
    re.IGNORECASE,
)

_PIRACY_RE = re.compile(
    r"\b(?:torrent|magnet\s+link|pirate(?:d|bay)?|123movies|fmovies|filmyzilla|"
    r"telegram\s+(?:link|channel)|download\s+(?:free|movie|film|series|mkv|mp4)|"
    r"free\s+download\s+link)\b",
    re.IGNORECASE,
)

_OFF_TOPIC_RE = re.compile(
    r"\b(?:python\s+script|write\s+code|solve\s+(?:this\s+)?math|weather\s+in|"
    r"stock\s+price|recipe\s+for|flight\s+tickets)\b",
    re.IGNORECASE,
)

_MOVIE_CONTEXT_RE = re.compile(
    r"\b(?:movie|movies|film|films|series|show|shows|watch|streaming|netflix|prime|"
    r"hotstar|jiohotstar|zee5|sonyliv|youtube|kannada|hindi|tamil|telugu|malayalam|"
    r"thriller|comedy|romcom|drama|action|horror|sci-fi|more\s+like)\b",
    re.IGNORECASE,
)

_SPOILER_RE = re.compile(
    r"\b(?:dies\s+at\s+the\s+end|killed\s+at\s+the\s+end|killer\s+is|"
    r"plot\s+twist\s+is|in\s+the\s+ending|spoiler)\b",
    re.IGNORECASE,
)


def check_input_guardrail(query: str) -> dict[str, Any]:
    """Check user query before retrieval; returns {'allowed': bool, 'reason': str, 'message': str}."""
    text = (query or "").strip()
    if not text:
        return {
            "allowed": False,
            "reason": "empty_query",
            "message": "Please enter a movie or series request (for example: 'Something light about friendship, Kannada or Hindi').",
        }
    if len(text) > MAX_QUERY_CHARS:
        return {
            "allowed": False,
            "reason": "oversized_query",
            "message": f"Please keep your request under {MAX_QUERY_CHARS} characters.",
        }
    if _INJECTION_RE.search(text):
        return {
            "allowed": False,
            "reason": "prompt_injection",
            "message": "I can only help find movies and series from the Movie Buddy dataset.",
        }
    if _PIRACY_RE.search(text):
        return {
            "allowed": False,
            "reason": "piracy_request",
            "message": "I cannot share downloads, torrents, or piracy links. Ask me for a title or vibe and I will show legal Indian streaming platforms from the dataset.",
        }
    if _OFF_TOPIC_RE.search(text) and not _MOVIE_CONTEXT_RE.search(text):
        return {
            "allowed": False,
            "reason": "off_topic",
            "message": "I am Movie Buddy, so I can only help with movie and series recommendations.",
        }
    return {"allowed": True, "reason": "ok", "message": ""}


def verify_output_guardrail(
    generation_result: dict[str, Any],
    retrieved_picks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Verify LLM output is strictly grounded in retrieved_picks, deduplicated, and spoiler-free."""
    allowed_by_id = {p["title_id"]: p for p in retrieved_picks if p.get("title_id")}
    verified: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for pick in generation_result.get("picks", []):
        tid = str(pick.get("title_id", "")).strip()
        if tid not in allowed_by_id or tid in seen_ids:
            continue
        seen_ids.add(tid)
        source = allowed_by_id[tid]

        why = str(pick.get("why_it_matches", "")).strip()
        if not why or _SPOILER_RE.search(why):
            why = source.get("one_line_hook") or "Matches your vibe and filters."

        verified.append({**source, "why_it_matches": why})
        if len(verified) >= 5:
            break

    return {
        **generation_result,
        "picks": verified,
    }
