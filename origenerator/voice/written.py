from __future__ import annotations

from funestra.as_he_reads_it import as_he_reads_it

from origenerator import gallery
from origenerator.setter_voice import setter_spelling
from origenerator.voice.app_commands import app_command_spelling


def as_the_app_writes_it(text: str) -> str:
    spelled = (app_command_spelling(text) or gallery.recognized_spelling(text)
               or setter_spelling(text) or text)
    return as_he_reads_it(spelled)
