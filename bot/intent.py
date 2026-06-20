"""Natural language intent parsing for Telegram chat."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum, auto

from bot.config import RepoConfig


class IntentKind(Enum):
    SCAN_ALL = auto()
    SCAN_ONE = auto()
    DIGEST_ALL = auto()
    DIGEST_ONE = auto()
    CHECK_ALL = auto()
    STATUS = auto()
    HELP = auto()
    AMBIGUOUS_REPO = auto()
    UNKNOWN = auto()


@dataclass
class ParsedIntent:
    kind: IntentKind
    repo: RepoConfig | None = None
    candidates: list[RepoConfig] | None = None
    raw: str = ""


def _normalize(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[''`]", "", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> set[str]:
    stop = {"the", "a", "an", "my", "on", "for", "in", "to", "me", "give", "get", "please", "repo", "repository", "repositories", "every", "all", "each"}
    return {t for t in _normalize(text).split() if t not in stop and len(t) > 1}


def _contains_word(text: str, word: str) -> bool:
    return bool(re.search(rf"\b{re.escape(word)}\b", text))


def match_repo(text: str, repos: list[RepoConfig]) -> tuple[RepoConfig | None, list[RepoConfig]]:
    """Fuzzy match repo name from user text. Returns (match, ambiguous_candidates)."""
    norm_text = _normalize(text)
    text_tokens = _tokens(text)

    scores: list[tuple[int, RepoConfig]] = []
    for repo in repos:
        name_norm = _normalize(repo.name)
        name_tokens = set(name_norm.split())
        slug = _normalize(repo.url.split("/")[-1].replace("-", " "))

        score = 0
        if name_norm in norm_text or norm_text in name_norm:
            score += 100
        if len(slug) >= 4 and _contains_word(norm_text, slug.replace(" ", " ")):
            score += 80
        elif len(slug) >= 4 and slug in norm_text:
            score += 80
        overlap = len(text_tokens & name_tokens)
        score += overlap * 15
        for tok in text_tokens:
            if len(tok) >= 3 and (tok in name_norm or (len(slug) >= 4 and tok in slug)):
                score += 5
        if score > 0:
            scores.append((score, repo))

    if not scores:
        return None, []

    scores.sort(key=lambda x: -x[0])
    best_score, best = scores[0]

    if best_score < 10:
        return None, []

    # Ambiguous if second candidate close in score
    if len(scores) > 1 and scores[1][0] >= best_score * 0.7:
        candidates = [s[1] for s in scores[:3] if s[0] >= best_score * 0.7]
        if len(candidates) > 1:
            return None, candidates

    return best, []


def parse_intent(message: str, repos: list[RepoConfig]) -> ParsedIntent:
    raw = message.strip()
    norm = _normalize(raw)

    if not norm:
        return ParsedIntent(kind=IntentKind.UNKNOWN, raw=raw)

    if norm in ("help", "start", "what can you do", "commands"):
        return ParsedIntent(kind=IntentKind.HELP, raw=raw)

    if norm in ("status", "health", "what repos", "bot status"):
        return ParsedIntent(kind=IntentKind.STATUS, raw=raw)

    scan_words = ("scan", "bug", "bugs", "critical", "security", "vulnerability", "audit")
    digest_words = ("digest", "daily", "report", "reports", "update", "updates", "changes", "changelog", "activity")
    check_words = ("check", "stability")

    has_scan = any(_contains_word(norm, w) for w in scan_words)
    has_digest = any(_contains_word(norm, w) for w in digest_words)
    has_check = any(_contains_word(norm, w) for w in check_words)
    has_all = any(_contains_word(norm, w) for w in ("all", "every", "each")) or "every repository" in norm

    repo_match, ambiguous = match_repo(raw, repos)

    if ambiguous:
        return ParsedIntent(kind=IntentKind.AMBIGUOUS_REPO, candidates=ambiguous, raw=raw)

    # Prefer digest over scan when both keywords present and digest-ish phrasing
    if has_digest and not has_scan:
        if repo_match:
            return ParsedIntent(kind=IntentKind.DIGEST_ONE, repo=repo_match, raw=raw)
        if has_all:
            return ParsedIntent(kind=IntentKind.DIGEST_ALL, raw=raw)
        return ParsedIntent(kind=IntentKind.DIGEST_ALL, raw=raw)

    if has_scan and not has_digest:
        if repo_match:
            return ParsedIntent(kind=IntentKind.SCAN_ONE, repo=repo_match, raw=raw)
        if has_all or not repo_match:
            return ParsedIntent(kind=IntentKind.SCAN_ALL, raw=raw)

    if has_check:
        return ParsedIntent(kind=IntentKind.CHECK_ALL, raw=raw)

    if repo_match and not has_scan:
        return ParsedIntent(kind=IntentKind.DIGEST_ONE, repo=repo_match, raw=raw)

    if has_all:
        return ParsedIntent(kind=IntentKind.DIGEST_ALL, raw=raw)

    return ParsedIntent(kind=IntentKind.UNKNOWN, raw=raw)


def format_ambiguous_prompt(candidates: list[RepoConfig]) -> str:
    names = ", ".join(f"<i>{r.name}</i>" for r in candidates)
    return f"Which repository did you mean? {names}"
