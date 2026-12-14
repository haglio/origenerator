from __future__ import annotations

from origenerator.workflows.base import ParamDef, ParamType, chained_to


def _origin(pd: ParamDef) -> tuple[float, float]:
    step = pd.step or 1
    return (pd.min_val or 0) % step, step


def _nearest_on_grid(value: float, pd: ParamDef) -> float:
    origin, step = _origin(pd)
    return origin + max(0, round((value - origin) / step)) * step


def _last_on_grid(pd: ParamDef) -> float | None:
    if pd.max_val is None:
        return None
    origin, step = _origin(pd)
    return origin + (pd.max_val - origin) // step * step


def on_grid(value: float, pd: ParamDef) -> float:
    snapped = _nearest_on_grid(value, pd)
    last = _last_on_grid(pd)
    if last is not None:
        snapped = min(snapped, last)
    return max(snapped, pd.min_val) if pd.min_val is not None else snapped


def frames_for_seconds(seconds: float, rate: float, pd: ParamDef) -> int:
    return int(on_grid(seconds * rate, pd))


def seconds_for_frames(frames: int, rate: float, pd: ParamDef) -> float:
    exact = frames / rate
    for places in range(3):
        candidate = round(exact, places)
        if _nearest_on_grid(candidate * rate, pd) == frames:
            return candidate
    return exact


def lasting(params: dict, workflow, seconds: float) -> dict:
    pd = next(pd for pd in workflow.param_definitions() if pd.key == "frame_count")
    frames = frames_for_seconds(seconds, pd.shown_in_seconds_at, pd)
    if "scene_frames" not in params:
        return {**params, "frame_count": frames}
    scenes = [int(count) for count in params["scene_frames"] or [frames]]
    return {**params, "frame_count": frames,
            "scene_frames": chained_to(frames, scenes, int(pd.min_val))}


SECONDS_A_FLICK_LIST_REACHES = 3


def flick_lengths(shortest: int, step: int, fps: float) -> list[int]:
    reach = SECONDS_A_FLICK_LIST_REACHES * fps
    lengths = [shortest]
    while lengths[-1] < reach:
        lengths.append(lengths[-1] + step)
    return lengths


def stored_number(pd: ParamDef, shown):
    return (frames_for_seconds(shown, pd.shown_in_seconds_at, pd) if pd.shown_in_seconds_at
            else clamped_number(pd, shown))


def shown_number(pd: ParamDef, stored):
    return (seconds_for_frames(stored, pd.shown_in_seconds_at, pd) if pd.shown_in_seconds_at
            else clamped_number(pd, stored))


def clamped_number(pd: ParamDef, value):
    if value is None:
        value = pd.default
    if pd.step:
        value = on_grid(value, pd)
    if pd.min_val is not None:
        value = max(pd.min_val, value)
    if pd.max_val is not None:
        value = min(pd.max_val, value)
    return round(value) if pd.type == ParamType.INT else float(value)
