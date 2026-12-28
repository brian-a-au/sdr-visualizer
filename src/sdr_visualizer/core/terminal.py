"""Show untrusted text on a terminal without letting it act on the terminal."""

from __future__ import annotations

import sys
import unicodedata


def visible_text(value: str) -> str:
    """Write each character that a terminal acts on, or that nobody can see, as its escape.

    Python also calls every space but the plain one unprintable. Those stay,
    because names have them and they do nothing.
    """
    return "".join(
        character
        if character.isprintable() or unicodedata.category(character) == "Zs"
        else _escape(ord(character))
        for character in value
    )


def _escape(codepoint: int) -> str:
    return f"\\u{codepoint:04X}" if codepoint <= 0xFFFF else f"\\U{codepoint:08X}"


def say(message: str) -> None:
    """Print one message on stderr, which is always one line.

    The whole message is escaped, and not only the values in it, so a message
    cannot leave one out.
    """
    print(visible_text(message), file=sys.stderr)  # noqa: T201, TID251
