"""Which modules may need Qt.

Each module is imported in a fresh interpreter, because PySide6 is already loaded in this process.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest

from origenerator import config, provenance, speech
from origenerator.db import Database

REPO_ROOT = Path(__file__).resolve().parents[1]

QT_FREE = (
    "origenerator.prompt_diff",
    "origenerator.prompt_edit",
    "origenerator.request_seed_remake",
    "origenerator.generation_config",
    "origenerator.action_settings",
    "origenerator.gallery",
    "origenerator.experiments.policy",
    "origenerator.gallery.tree",
    "origenerator.search",
    "origenerator.app",
    "origenerator.boot_passes",
    "origenerator.passes_on_the_files",
    "origenerator.comfyui_api",
    "origenerator.completion",
    "origenerator.inflight",
    "origenerator.queue_line",
    "origenerator.gallery.combine",
    "origenerator.gui.param_sections",
    "origenerator.navigation",
    "origenerator.gui.hud_nav_map",
    "origenerator.slideshow",
    "origenerator.app_state",
    "origenerator.voice.dictation",
    "origenerator.voice.text",
    "origenerator.favorite_reconcile",
    "origenerator.base_backfill",
    "origenerator.export_lane",
    "origenerator.importer",
    "origenerator.db",
    "origenerator.trash_collection",
    "origenerator.branch_session",
    "origenerator.content",
    "origenerator.config",
    "origenerator.undo_stack",
    "origenerator.gallery_edits",
    "origenerator.run_toast",
    "origenerator.timing",
    "origenerator.file_refs",
    "origenerator.generation_metadata",
    "origenerator.workflows.derived_size",
    "origenerator.item_orientation",
    "origenerator.spin_arrows",
    "origenerator.slideshow_buttons",
    "origenerator.osr2_controls_commands",
    "origenerator.funestras_engine",
    "origenerator.gui.picking",
    "origenerator.gui.slideshow_set",
    "origenerator.nav_map",
    "origenerator.gui.modify_batch",
    "origenerator.fun_time_mode",
)

NEEDS_QT = (
    "origenerator.comfyui_client",
    "origenerator.icon_design",
)


def _printed_after_importing(module: str, expression: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(REPO_ROOT), os.environ.get("PYTHONPATH", "")) if p)
    return subprocess.run(
        [sys.executable, "-c",
         ("import sys\n"
         "import origenerator.content as content\n"
         "content.LOCAL_CONTENT = content.EXAMPLE_CONTENT\n"
         f"import {module}\n"
         f"print({expression})")],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False,
    )


def _importing_alone(module: str, what: str) -> subprocess.CompletedProcess:
    return _printed_after_importing(module, f'"{what}" in sys.modules')


def _loaded_after_importing(module: str, what: str) -> bool:
    result = _importing_alone(module, what)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip() == "True"


def _database_modules_loaded_by(module: str) -> list[str]:
    result = _printed_after_importing(
        module, "sorted(name for name in sys.modules"
                " if name == 'origenerator.db' or name.startswith('origenerator.db_'))")
    assert result.returncode == 0, result.stderr
    return ast.literal_eval(result.stdout.strip())


@pytest.mark.parametrize("module", QT_FREE)
def test_a_module_that_claims_to_be_qt_free_is(module):
    assert _loaded_after_importing(module, "PySide6") is False


def test_what_windows_runs_on_a_toast_click_loads_no_qt():
    assert _loaded_after_importing("origenerator.app_link", "PySide6") is False, (
        "Qt-free, because this is what runs on a click: a fresh process every time, whose whole"
        " job is over before the app it starts has drawn anything")


@pytest.mark.parametrize("module", ["origenerator.landed_while_away",
                                    "origenerator.toast_raising",
                                    "origenerator.windows_toast",
                                    "origenerator.single_instance"])
def test_what_a_closing_copy_starts_to_wait_out_its_runs_loads_no_qt(module):
    assert _loaded_after_importing(module, "PySide6") is False, (
        "Qt-free, because a closing copy starts a process of its own to wait out its runs in"
        " flight, which raises the toast when one lands and asks the one-copy rule whether the"
        " app is back")


def test_the_experiment_policy_asks_no_language_model():
    assert _loaded_after_importing(
        "origenerator.experiments.policy", "origenerator.local_llm") is False, \
        "it works from the gallery's rows alone, so it runs offline and with a random source handed in"


def test_the_voice_router_routes_and_leaves_the_doing_to_its_host():
    router = REPO_ROOT / "origenerator" / "gui" / "voice_router.py"
    imported = [ast.unparse(node) for node in ast.walk(ast.parse(router.read_text(encoding="utf-8")))
                if isinstance(node, (ast.Import, ast.ImportFrom))]
    does_the_doing = ("slideshow_director", "job_queue", "comfyui_client")

    assert not [line for line in imported if any(name in line for name in does_the_doing)], (
        "what it does not hold is the doing: a slideshow's own words went to the slideshows, a "
        "Gallery pane button's press is the button's own click, and the orders about an image "
        "stay with the seams that run them")


def test_no_window_of_this_apps_fills_the_screen():
    package = REPO_ROOT / "origenerator"
    filling_the_screen = {path.relative_to(package).as_posix() for path in package.rglob("*.py")
                          if "showFullScreen" in path.read_text(encoding="utf-8")}

    assert filling_the_screen == set(), (
        "what fills a screen with an item is a slideshow's Funestra, a program of its own, "
        "which this app places on a monitor; no window of this app's does")


OPENS_WINDOWS = {"action_setter_tool.py", "app.py", "default_animation_settings.py", "downtime.py",
                 "hosted_rehearsal.py", "own_window.py"}


def test_only_what_opens_a_window_imports_the_widget_package():
    package = REPO_ROOT / "origenerator"
    reaching_in = {
        path.relative_to(package).as_posix() for path in package.rglob("*.py")
        if "gui" not in path.relative_to(package).parts
        and any(isinstance(node, (ast.Import, ast.ImportFrom))
                and ("origenerator.gui" in ast.unparse(node)
                     or ast.unparse(node).startswith("from origenerator import gui"))
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))}

    assert reaching_in == OPENS_WINDOWS, "imports run upward: nothing below the widgets reaches in"


def test_the_language_model_is_asked_on_this_machine():
    assert urlparse(config.LOCAL_LLM_BASE_URL).hostname == "localhost", (
        "no prompt leaves the machine")


def test_every_unstamped_row_is_stamped_in_one_write(tmp_path):
    db = Database(tmp_path / "t.db")
    writes = []
    fill_in = db.fill_in
    db.fill_in = lambda *args: writes.append(1) or fill_in(*args)

    provenance.stamp_unstamped(db, history=lambda _workflow: [])

    assert writes == [1], "a commit for each row took half a minute of the launch that writes them all"


def test_the_action_settings_load_no_database():
    assert _database_modules_loaded_by("origenerator.action_settings") == []


def test_the_trash_that_moves_files_knows_no_record_and_no_hold_time():
    assert _database_modules_loaded_by("origenerator.trash") == [], (
        "how long a batch is held is the Trash collection's to decide")
    assert _loaded_after_importing("origenerator.trash", "origenerator.trash_collection") is False


def test_the_folder_types_and_their_walkers_lean_on_nothing_else_of_this_app():
    groups = ast.parse((REPO_ROOT / "origenerator" / "gallery" / "groups.py").read_text(
        encoding="utf-8"))
    imported = {node.module or "" for node in ast.walk(groups) if isinstance(node, ast.ImportFrom)}

    assert not [module for module in imported if module.startswith(("origenerator", "."))], (
        "the walkers need only the folder types, so they live with them and not with the tree's builder")


def test_the_output_files_module_leans_on_nothing_of_the_folder_tree():
    output = ast.parse((REPO_ROOT / "origenerator" / "gallery" / "output.py").read_text(
        encoding="utf-8"))
    imported = {node.module or "" for node in ast.walk(output) if isinstance(node, ast.ImportFrom)}

    assert not [module for module in imported
                if module.endswith((".tree", ".groups", ".keys"))]


def test_one_module_alone_puts_a_question_to_the_language_model():
    package = REPO_ROOT / "origenerator"
    asking = {path.relative_to(package).as_posix() for path in package.rglob("*.py")
              if "/api/chat" in path.read_text(encoding="utf-8")}

    assert asking == {"local_llm.py"}, "a second way to the model would answer the same words two ways"


def test_the_settings_load_no_database():
    assert _database_modules_loaded_by("origenerator.config") == [], (
        "nearly every module reads the settings, so a database module loaded by them is loaded by all")


def test_timing_loads_no_database():
    assert _database_modules_loaded_by("origenerator.timing") == []


@pytest.mark.parametrize("module", NEEDS_QT)
def test_the_modules_that_do_need_qt_are_only_these(module):
    assert _loaded_after_importing(module, "PySide6") is True, (
        "the control: without it the Qt-free lists could pass by importing nothing at all, and"
        " the boundary would be decorative")


OUTSIDE_THE_WIDGETS = (
    "radio",
    "osr2_controls_commands",
    "fun_time_bridge",
    "item_orientation",
    "script_on_the_funestra",
    "osr2_motion_driver",
    "slideshow_buttons",
    "spin_arrows",
)


@pytest.mark.parametrize("module", OUTSIDE_THE_WIDGETS)
def test_the_app_own_machinery_is_not_in_the_widget_package(module):
    here = (REPO_ROOT / "origenerator" / f"{module}.py").exists()
    among_the_widgets = (REPO_ROOT / "origenerator" / "gui" / f"{module}.py").exists()

    assert (here, among_the_widgets) == (True, False), (
        "the app's own machinery left the widget package because importing a gui module dragged"
        " device I/O and filesystem IPC with it, and a reader after the app's IPC contract had"
        " to know to look among the widgets to find it")


def test_the_folder_tree_draws_folders_it_is_handed_and_knows_no_gallery():
    assert _loaded_after_importing("origenerator.gui.folder_tree", "origenerator.gallery") is False, (
        "it is handed the role its rows carry their folders in, which of them is All, and what each"
        " row takes, so it draws any tree of folders")


def test_populate_is_run_with_no_gallery_and_no_job():
    assert _loaded_after_importing(
        "origenerator.gui.populate_controller", "origenerator.gui.gallery_view") is False, (
        "it reaches the gallery only through the launch it is handed and the outcomes it is told")
    for job_module in ("origenerator.gui.job_queue", "origenerator.gui.generation_job"):
        assert _loaded_after_importing("origenerator.gui.populate_controller", job_module) is False


def test_the_lines_rules_ask_no_server():
    assert _loaded_after_importing("origenerator.queue_line", "origenerator.comfyui_api") is False, (
        "pure rules, so they are tested with no ComfyUI running")


def test_file_refs_leans_on_neither_the_gallery_nor_the_workflows():
    assert _loaded_after_importing("origenerator.file_refs", "origenerator.gallery") is False
    assert _loaded_after_importing("origenerator.file_refs", "origenerator.workflows") is False


def test_derived_size_imports_no_workflow_so_the_form_and_the_workflows_share_it():
    source = (REPO_ROOT / "origenerator" / "workflows" / "derived_size.py").read_text(encoding="utf-8")
    imported = [node.module for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.ImportFrom) and node.module]

    assert not [module for module in imported if module.startswith("origenerator.workflows")]


def test_the_combine_is_drawn_with_no_database():
    assert _database_modules_loaded_by("origenerator.gui.combine") == [], (
        "the Combine only reports what was asked for; its controller owns the database")


def test_a_job_is_followed_with_no_database_of_its_own():
    assert _database_modules_loaded_by("origenerator.gui.generation_job") == [], (
        "a job owns no database: whoever launched it decides what to keep of it")


def test_speech_imports_alone_without_the_workflows_package():
    result = _importing_alone("origenerator.speech", "origenerator.workflows")

    assert (result.returncode, result.stdout.strip()) == (0, "False"), (
        "speech.py cannot import the workflows package at load, since that package imports "
        "speech.py back")


def _modules_imported_by(source_file: str) -> set[str]:
    tree = ast.parse((REPO_ROOT / source_file).read_text(encoding="utf-8"))
    named = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    named |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
              for alias in node.names}
    return named - {"__future__"}


def _beyond_the_standard_library(modules: set[str]) -> set[str]:
    return {module for module in modules if module.split(".")[0] not in sys.stdlib_module_names}


def test_the_undo_stack_knows_nothing_of_what_it_undoes():
    assert _beyond_the_standard_library(_modules_imported_by("origenerator/undo_stack.py")) == set(), (
        "entirely generic: nothing in it knows what a generation is")


def test_the_voice_text_leans_on_nothing():
    assert _beyond_the_standard_library(_modules_imported_by("origenerator/voice/text.py")) == set(), (
        "the matchers that call it live in the workflows and the gallery as well as in the voice code")


def test_the_dictation_is_text_in_and_text_out():
    assert _beyond_the_standard_library(_modules_imported_by("origenerator/voice/dictation.py")) == {
        "origenerator.voice.text"}, (
        "no microphone and no model: the listener owns one and feeds it each transcription")


def test_the_script_that_speaks_imports_nothing_of_this_app():
    assert speech.WORKER.parent == REPO_ROOT / "tools", (
        "outside the package, so the family's dependency gate, which reads the package and not "
        "tools/, never asks the app to declare the voice's torch")
    imported = _modules_imported_by("tools/speech_worker.py")

    assert not [module for module in imported if module.split(".")[0] == "origenerator"], (
        "it is run by path under the speech environment's own Python, which has none of this app installed")


@pytest.mark.parametrize("surface", ["inflight_tile", "job_queue_view", "hud_queue"])
def test_a_surface_showing_work_in_flight_never_reaches_the_job(surface):
    tree = ast.parse((REPO_ROOT / "origenerator" / "gui" / f"{surface}.py").read_text(encoding="utf-8"))
    reached = _modules_imported_by(f"origenerator/gui/{surface}.py")
    reached |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                for alias in node.names}

    assert not {name for name in reached
                if name.split(".")[-1] in ("generation_job", "job_queue") or "db" in name.split(".")[-1].split("_")}, (
        "each is handed one record per job, what to draw and how to stop it and go to it, so none "
        "knows where a job came from")


def test_the_drag_of_a_generation_leans_on_no_widget_of_this_app():
    assert _beyond_the_standard_library(
        _modules_imported_by("origenerator/gui/generation_drag.py")) == {"PySide6.QtCore"}, (
        "in a module of its own so a plain media widget does not have to depend on the item tile "
        "just for the type")


def test_the_job_queues_tiles_are_put_together_with_nothing_that_draws():
    assert _loaded_after_importing("origenerator.gui.inflight_items", "PySide6.QtGui") is False, (
        "a join over four sources and no rendering at all, which is why they are built outside "
        "the Gallery pane")
