from __future__ import annotations

import json
import sys
from typing import TextIO

from origenerator.action_vocabulary import actions_heard_as
from origenerator.voice.app_commands import AppCommand, phrases_for
from origenerator.voice.commands import hosted_phrases
from origenerator.voice.dictation import LEAD_WORDS, request_bias
from origenerator.voice.written import as_the_app_writes_it


def main(out: TextIO) -> None:
    json.dump({"phrases": sorted(hosted_phrases()), "openers": list(LEAD_WORDS),
               "speech_hint": request_bias(),
               "lock_phrases": sorted(phrases_for(AppCommand.LOCK)),
               "labels_heard_as": actions_heard_as(), "written_as": _written_as()}, out)


def _written_as() -> dict[str, str]:
    return {phrase: written for phrase in sorted(hosted_phrases())
            if (written := as_the_app_writes_it(phrase)) != phrase}


if __name__ == "__main__":
    main(sys.stdout)
