from __future__ import annotations

from voice_core.spelling import numbers_as_digits

from origenerator.voice.text import words


def run_together(text: str | None) -> str:
    return "".join(numbers_as_digits(words(text, keep_digits=True)))
