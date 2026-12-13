from __future__ import annotations

from functools import lru_cache
from pathlib import Path, PurePosixPath

from app_support import library_layout

from origenerator import config
from origenerator.content import item_words
from origenerator.display_names import in_parentheses, shown_name
from origenerator.media import ItemType, MediaType
from origenerator.workflows.base import ParamDef, ParamType
from origenerator.workflows.outside import MadeElsewhereWorkflow, outside_source

_PREFIX = "non-ai:"
FOLDER_KEY = "folder"
TITLE_KEY = "title"
VERSION_GROUP_KEY = "version_group"
VIDEO_ID_KEY = "video_id"
OTHER = "other"


def non_ai_workflow(folder: str) -> str:
    return _PREFIX + folder


def folder_named(folder: str) -> str:
    return " ".join(_named_and_inside(folder)[0])


def shown_inside(folder: str) -> str:
    named, inside = _named_and_inside(folder)
    return shown_folder("/".join(inside or named[-1:]))


def _named_and_inside(folder: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parts = PurePosixPath(folder).parts
    in_the_name = 1 if parts[:1] == (library_layout.GENAUMACHER,) else 2
    return parts[:in_the_name], parts[in_the_name:]


def folder_of_what_is_filed_at(filed: library_layout.Place) -> str:
    flat = filed.presentation == library_layout.FLAT
    if filed.category == library_layout.GENAUMACHER:
        return f"{filed.category}/{filed.subcategory if flat else library_layout.VR}"
    return f"{filed.subcategory}/{filed.category}" if flat else f"{library_layout.VR}/{filed.category}/{filed.subcategory}"


@lru_cache(maxsize=1)
def _folders_named(folders: tuple[Path, ...], named_from: Path) -> frozenset[str]:
    return frozenset(folder_named(folder.relative_to(named_from).as_posix()) for folder in folders)


def where_genaus_flicks_are_named_from() -> Path:
    return config.GENAU_DIR.parent


def genau_keeps(folder: str) -> bool:
    if config.OUTPUT_PLACES.reorganized_library is not None:
        return folder == library_layout.GENAUMACHER
    return folder in _folders_named(tuple(config.GENAU_FLICKS_NO_MODEL_MADE),
                                    where_genaus_flicks_are_named_from())


def non_ai_folder(workflow_name: str | None) -> str | None:
    if workflow_name and workflow_name.startswith(_PREFIX):
        return workflow_name.removeprefix(_PREFIX)
    return None


def shown_folder(folder: str) -> str:
    first, _space, rest = folder.partition(" ")
    shown = in_parentheses() if first == OTHER else first[:1].upper() + first[1:]
    return f"{shown} {rest}".rstrip()


FOLDER_KINDS = ("non_ai", "site", "workflow")


def folder_kind(workflow_name: str | None) -> str:
    if non_ai_folder(workflow_name) is not None:
        return "non_ai"
    return "site" if outside_source(workflow_name) is not None else "workflow"


class NonAiWorkflow(MadeElsewhereWorkflow):
    version = "non_ai"
    output_type = MediaType.VIDEO

    def __init__(self, folder: str):
        self.name = non_ai_workflow(folder)
        self._folder = folder

    @property
    def display_name(self) -> str:
        return shown_name(self.name, otherwise=shown_folder(self._folder))

    @property
    def item_type(self) -> ItemType:
        return ItemType.FLICK if genau_keeps(self._folder) else ItemType.VIDEO

    @property
    def why_it_cannot_be_made_again(self) -> str:
        return (f"A Non-AI {item_words(self.item_type)[0]} wasn't generated, "
                "so it can't be made again")

    @property
    def why_it_has_no_settings(self) -> str:
        return (f"This {item_words(self.item_type)[0]} wasn't generated, "
                "so it has no generation settings.")

    def param_definitions(self) -> list[ParamDef]:
        return [ParamDef(FOLDER_KEY, "Folder", ParamType.STR, "")]
