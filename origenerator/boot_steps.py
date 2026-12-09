from __future__ import annotations

from origenerator.boot_passes import asking_comfyui, without_comfyui

STARTING_THE_SERVER = "Starting ComfyUI server..."
STARTING_PCLOUD = "Starting pCloud..."
OPENING_THE_LIBRARY = "Opening the image library..."
CONNECTING = "Connecting to ComfyUI..."
BUILDING_THE_INTERFACE = "Building the interface..."


_WEIGHTS = {STARTING_THE_SERVER: 4.0, STARTING_PCLOUD: 0.1, OPENING_THE_LIBRARY: 1.0,
            CONNECTING: 0.5, BUILDING_THE_INTERFACE: 3.0}
_EACH_PASS_WEIGHS = 0.3


def _weighed(*steps) -> tuple[tuple[str, float], ...]:
    return tuple((step, _WEIGHTS[step]) if isinstance(step, str) else step for step in steps)


def _passes_said(maintenance) -> tuple[tuple[str, float], ...]:
    return tuple((boot_pass.status, _EACH_PASS_WEIGHS) for boot_pass in maintenance
                 if boot_pass.status)


def boot_steps(maintenance) -> tuple[tuple[str, float], ...]:
    return _weighed(STARTING_THE_SERVER, STARTING_PCLOUD, OPENING_THE_LIBRARY,
                    *_passes_said(maintenance), CONNECTING, BUILDING_THE_INTERFACE)


def hosted_boot_steps(maintenance) -> tuple[tuple[str, float], ...]:
    return _weighed(OPENING_THE_LIBRARY, CONNECTING, BUILDING_THE_INTERFACE,
                    *_passes_said(without_comfyui(maintenance)), STARTING_THE_SERVER,
                    *_passes_said(asking_comfyui(maintenance)))
