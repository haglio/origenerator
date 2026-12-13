from __future__ import annotations

from app_support.osr2_hold import PARK
from funestra.testing import FakeOsr2

from origenerator.osr2 import format_position


class FakeBroker:
    def __init__(self):
        self.positions = []
        self.asked = []
        self.wanted = []

    def want(self, wanted):
        self.wanted.append(wanted)

    def send_position(self, pos, interval_ms):
        self.positions.append((pos, interval_ms))

    def ask(self, verb):
        self.asked.append(verb)

    @property
    def parked(self):
        return self.asked.count(PARK)


class BrokerWithAnOsr2(FakeBroker):
    def __init__(self, *, standing_at):
        super().__init__()
        self.osr2 = FakeOsr2(standing_at=standing_at)

    def send_position(self, pos, interval_ms):
        super().send_position(pos, interval_ms)
        return self.osr2.send(format_position(pos, interval_ms))
