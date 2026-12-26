from __future__ import annotations

import json

from tests.children import run_python

_A_PROGRAM_HOLDING_A_LIBRARY = """
import gc, json, weakref
from origenerator.loaded_for_good import left_alone_while_it_runs


class Closed:
    pass


gc.disable()
library = [{"item": [n], "files": [{"name": [n]}]} for n in range(20000)]
gc.collect(1)
searches = []
gc.callbacks.append(lambda phase, search: searches.append((search["generation"], gc.get_freeze_count() > 80000)))
while_it_runs = left_alone_while_it_runs()
while_it_runs.__enter__()()
gc.callbacks.clear()
left_alone = gc.get_freeze_count()

closed_since = []
for n in range(400):
    tab = Closed()
    tab.itself, tab.library = tab, library
    closed_since.append(weakref.ref(tab))
    del tab
    gc.collect(1)

left_alone_still = gc.get_freeze_count()
while_it_runs.__exit__(None, None, None)

print(json.dumps({"left alone": left_alone > 80000,
                  "begins a new search without it": (2, True) in searches,
                  "left alone still": left_alone_still > 80000,
                  "left alone as it quits": gc.get_freeze_count(),
                  "closed and still held": sum(tab() is not None for tab in closed_since[:-10])}))
"""


def test_the_library_an_app_opened_with_is_never_searched_for_garbage_and_what_closes_since_still_goes():
    said = run_python(["-c", _A_PROGRAM_HOLDING_A_LIBRARY])

    assert json.loads(said.stdout) == {
        "left alone": True, "begins a new search without it": True, "left alone still": True,
        "left alone as it quits": 0,
        "closed and still held": 0}, (
        "one search of a library of 12,000 items for garbage held the window for 1.7 s")
