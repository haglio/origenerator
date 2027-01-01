from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

_A_LATER_PARTS_NODE = re.compile(r"s(\d+)_")


def part_prefix(index: int) -> str:
    return f"s{index}_"


def part_a_node_makes(node_id: str) -> int:
    later = _A_LATER_PARTS_NODE.match(node_id)
    return int(later[1]) if later else 0


class Segment(NamedTuple):
    index: int
    scene: int
    start: object
    length: int
    last: bool
    previous: object = None


@dataclass(frozen=True)
class NodeRefs:
    image: list
    model: list
    positive: list
    negative: list
    vae: list
    clip_ref: list | None = None


def frames_on_steps(frames: int, first: int, per_step: int) -> int:
    steps_past_the_first = -(-max(0, frames - first) // per_step)
    return first + steps_past_the_first * per_step


def lengths_of_parts(frame_count: int, longest: int,
                     on_the_models_steps: Callable[[int], int] = int) -> list[int]:
    lengths = [on_the_models_steps(min(frame_count, longest))]
    made = lengths[0]
    while made < frame_count:
        lengths.append(on_the_models_steps(min(longest, frame_count - made + 1)))
        made += lengths[-1] - 1
    return lengths
