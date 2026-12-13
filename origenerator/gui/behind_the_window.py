from __future__ import annotations

from collections.abc import Callable

from origenerator import provenance
from origenerator.boot_steps import RECONNECTING, STARTING_THE_SERVER
from origenerator.gui import job_queue
from origenerator.gui.off_thread import run_off_thread
from origenerator.opened_library import Library, reconnect_to_running_generations

DID_NOT_COME_UP = ("ComfyUI did not come up behind the window; the runs in flight at launch "
                   "are left for the next launch to reconnect")


def bring_comfyui_up_behind_the_window(library: Library, logger, *, owner,
                                       then: Callable[[], None],
                                       say: Callable[[str], None] | None = None) -> None:
    say = say or logger.info

    def came_up(up) -> None:
        if not up:
            logger.warning(DID_NOT_COME_UP)
            return
        say(RECONNECTING)
        reconnect_to_running_generations(library, logger)
        then()

    def bring_up() -> bool:
        provenance.read_which_commit_this_copy_runs()
        say(STARTING_THE_SERVER)
        starting = job_queue.BRING_UP_COMFYUI
        return starting is not None and starting()

    run_off_thread(bring_up, came_up, owner=owner, waits_long=True)
