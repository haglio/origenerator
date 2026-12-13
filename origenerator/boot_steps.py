from __future__ import annotations

STARTING_THE_SERVER = "Starting ComfyUI server..."
STARTING_PCLOUD = "Starting pCloud..."
OPENING_THE_LIBRARY = "Opening the image library..."
RECONNECTING = "Reconnecting to running generations..."
CONNECTING = "Connecting to ComfyUI..."
BUILDING_THE_INTERFACE = "Building the interface..."


_WEIGHTS = {STARTING_THE_SERVER: 4.0, STARTING_PCLOUD: 0.1, OPENING_THE_LIBRARY: 1.0,
            RECONNECTING: 0.3, CONNECTING: 0.5, BUILDING_THE_INTERFACE: 3.0}


def _weighed(*steps: str) -> tuple[tuple[str, float], ...]:
    return tuple((step, _WEIGHTS[step]) for step in steps)


BOOT_STEPS = _weighed(STARTING_THE_SERVER, STARTING_PCLOUD, OPENING_THE_LIBRARY, RECONNECTING,
                      CONNECTING, BUILDING_THE_INTERFACE)

HOSTED_BOOT_STEPS = _weighed(OPENING_THE_LIBRARY, CONNECTING, BUILDING_THE_INTERFACE,
                             STARTING_THE_SERVER, RECONNECTING)
