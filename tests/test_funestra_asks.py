from __future__ import annotations

import threading

from app_support.threading_utils import wait_until
from PySide6.QtCore import Qt

from origenerator.gui.funestra_asks import AsksFromTheFunestra


class _HandRungBell:
    def __init__(self, path) -> None:
        self.path = path
        self._rung = threading.Event()

    def wait(self, timeout: float | None) -> bool:
        rang = self._rung.wait(timeout)
        self._rung.clear()
        return rang

    def ring_here(self) -> None:
        self._rung.set()

    def close(self) -> None:
        pass


def test_what_a_funestra_asks_is_read_when_its_bell_rings_not_on_a_clock(tmp_path):
    asks_file = tmp_path / "asks.txt"
    bells: list[_HandRungBell] = []

    def a_bell(path):
        bells.append(_HandRungBell(path))
        return bells[-1]

    asks = AsksFromTheFunestra(asks_file, bell=a_bell)
    heard: list[str] = []
    asks.asked.connect(lambda line, _at: heard.append(line), Qt.ConnectionType.DirectConnection)
    listening = threading.Thread(target=asks.listen_until_stopped, daemon=True)
    listening.start()
    wait_until(lambda: bells)

    asks_file.write_text("focused\n", encoding="utf-8")
    bells[0].ring_here()
    wait_until(lambda: heard)
    asks.stop()
    listening.join()

    assert (bells[0].path, heard) == (asks_file, ["focused"])
