"""Shared UI helpers for all tools. Works on macOS and Linux terminals."""

import sys


def section(title: str) -> None:
    """Print a section header."""
    width = min(60, len(title) + 8)
    line = "─" * width
    print()
    print(line)
    print(f"  {title}")
    print(line)


def prompt(text: str, default: str = "") -> str:
    """Prompt with optional default; returns stripped input or default."""
    if default:
        display = f"{text} [{default}]"
    else:
        display = text
    try:
        raw = input(f"  {display}: ").strip()
    except EOFError:
        return default
    return raw if raw else default


def prompt_choice(text: str, choices: list[str], default: str = "") -> str:
    """Prompt until user enters one of the choices (or default). Case-insensitive."""
    choices_lower = [c.lower() for c in choices]
    default_lower = default.lower() if default else None
    while True:
        raw = prompt(text, default).strip().lower()
        if not raw and default_lower:
            return default
        if raw in choices_lower:
            return raw
        print(f"  Please enter one of: {', '.join(choices)}")
