from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from funestra.inclusion_pair import Included, geometry_pair

_WORDS = ("geometry", "orientation")

GEOMETRY_PRESSES: Mapping[str, Included] = MappingProxyType({
    f"{word}_{press.rpartition('_')[2]}": included
    for word in _WORDS for press, included in geometry_pair("").asked.items()})
