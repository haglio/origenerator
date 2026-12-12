from __future__ import annotations

from dataclasses import dataclass

from origenerator.media import MediaType
from origenerator.site_generation import Priced


@dataclass(frozen=True)
class PricesOf:
    site: str
    made: MediaType
    model: str
    duration: str = ""


class SitePrices:
    def __init__(self):
        self._costs: dict[PricesOf, dict[str, int]] = {}
        self._tokens_left: dict[str, int] = {}

    def costs(self, of: PricesOf) -> dict[str, int]:
        return dict(self._costs.get(of, {}))

    def tokens_left(self, site: str) -> int | None:
        return self._tokens_left.get(site)

    def knows(self, of: PricesOf) -> bool:
        return of in self._costs

    def take(self, of: PricesOf, priced: dict[str, Priced]) -> None:
        self._costs.setdefault(of, {}).update(
            (quality, each.costs) for quality, each in priced.items() if each.costs is not None)
        left = next((each.tokens_left for each in reversed(priced.values())
                     if each.tokens_left is not None), None)
        if left is not None:
            self._tokens_left[of.site] = left
