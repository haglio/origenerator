from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from funestra.inclusion_pair import Included, geometry_pair

GEOMETRY_PRESSES: Mapping[str, Included] = MappingProxyType({
    press.removeprefix("_"): included for press, included in geometry_pair("").asked.items()})
