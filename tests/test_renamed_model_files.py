from __future__ import annotations

import json

from origenerator import renamed_model_files
from origenerator.db import NewGeneration

_RENAMED = {"made_up_look.safetensors": "made_up_look_1.0.safetensors"}


def _added(db, prompt_id, *, params, workflow):
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="made_up",
                                       workflow_version="v001", params_json=json.dumps(params),
                                       workflow_json=json.dumps(workflow)))


def test_an_items_settings_and_graph_name_a_renamed_lora_by_its_new_name(db):
    _added(db, "made before the rename",
           params={"loras": [["made_up_look.safetensors", 0.8]]},
           workflow={"7": {"class_type": "LoraLoader",
                           "inputs": {"lora_name": "made_up_look.safetensors"}}})

    assert renamed_model_files.follow(db, _RENAMED) == 1

    item = db.get_generation("made before the rename")
    assert json.loads(item["params_json"]) == {"loras": [["made_up_look_1.0.safetensors", 0.8]]}
    assert json.loads(item["workflow_json"])["7"]["inputs"]["lora_name"] == "made_up_look_1.0.safetensors"


def test_words_that_only_contain_the_old_name_are_left_as_they_were(db):
    words = {"positive": "a made up line naming made_up_look.safetensors inside it"}
    _added(db, "words", params=words, workflow={})

    assert renamed_model_files.follow(db, _RENAMED) == 0

    assert json.loads(db.get_generation("words")["params_json"]) == words


def test_a_second_pass_changes_nothing(db):
    _added(db, "made before the rename", params={"lora": "made_up_look.safetensors"}, workflow={})
    renamed_model_files.follow(db, _RENAMED)

    assert renamed_model_files.follow(db, _RENAMED) == 0
