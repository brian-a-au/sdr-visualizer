"""Show untrusted text on a terminal without letting it act on the terminal."""

from __future__ import annotations


def visible_text(value: str) -> str:
    """Render terminal control bytes visibly so identifiers cannot alter the display."""
    visible = []
    for character in str(value):
        codepoint = ord(character)
        must_escape = codepoint < 32 or 127 <= codepoint <= 159 or 0xD800 <= codepoint <= 0xDFFF
        visible.append(f"\\u{codepoint:04X}" if must_escape else character)
    return "".join(visible)
