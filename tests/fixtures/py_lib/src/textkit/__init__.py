"""Tiny text helpers."""

import re


def slugify(text: str) -> str:
    """Lowercase, dash-separated slug."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def word_count(text: str) -> int:
    """Number of whitespace-separated words."""
    return len(text.split())


def _private():
    return None
