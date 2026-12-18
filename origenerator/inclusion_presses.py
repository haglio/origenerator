from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from funestra.inclusion_pair import Included, InclusionPair, geometry_pair, media_pair


def press_names(pair: InclusionPair) -> Mapping[str, Included]:
    return MappingProxyType({press.removeprefix("_"): included for press, included in pair.asked.items()})


MEDIA_PRESSES = press_names(media_pair(""))
GEOMETRY_PRESSES = press_names(geometry_pair(""))
