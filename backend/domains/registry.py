"""
Domain selection.

Engram's core — graph, retrieval, contradiction detection, grounding — is
domain-agnostic. Only the extraction prompt and any domain rules change.
This picks which one is active from an env var, so there is one codebase
rather than a fork per domain.

    ENGRAM_DOMAIN=collections

Defaults to "personal", which is the original behaviour.
"""
import os

DOMAIN = os.getenv("ENGRAM_DOMAIN", "personal").strip().lower()


def extraction_prompt(default: str) -> str:
    """
    Return the extraction prompt for the active domain.

    Takes the caller's default rather than importing it, so this module
    never imports extraction_agent — that would be a cycle.
    """
    if DOMAIN == "collections":
        from backend.domains.collections.extraction import EXTRACTION_PROMPT
        return EXTRACTION_PROMPT
    return default


def is_collections() -> bool:
    return DOMAIN == "collections"