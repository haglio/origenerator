from __future__ import annotations

import json
import os
import re
import struct
import threading
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from app_support.threading_utils import start_daemon_thread
from tokenizers import Regex, Tokenizer, models, normalizers, pre_tokenizers
from voice_core.loaded_models import LoadedModels

from origenerator import config
from origenerator.box_breaks import BOX_BREAK, flowed, prompt_boxes, unboxed
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.prompt_readers import (
    AUDIO_PROMPT_KEYS,
    CLAP,
    CLIP,
    GEMMA4,
    QWEN3VL,
    READING_WEIGHT_MARKS_AS_WORDS,
    T5,
    UMT5,
)

READ_IN_PIECES = "in pieces"
READ_WHOLE = "whole"
CUT_OFF = "cut off"

_TEXT_ENCODER_PROMPTS = ("positive_prompt", "negative_prompt")
_CLIP_PIECE = 75
_CLIP_PHRASE_TOO_SHORT_TO_SPLIT = 8
_CLIP_WORDS = Regex(r"""'s|'t|'re|'ve|'m|'ll|'d|[\p{L}]+|[\p{N}]|[^\s\p{L}\p{N}]+""")
_QWEN_WORDS = Regex(r"""(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}|"""
                    r""" ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+""")
_SPIECE_UNKNOWN = 2
_MODEL_PIECES, _MODEL_NORMALIZER, _NORMALIZER_CHARSMAP = 1, 3, 2
_PIECE_TEXT, _PIECE_SCORE, _PIECE_KIND = 1, 2, 3
_WIRE_VARINT, _WIRE_FIXED64, _WIRE_BYTES = 0, 1, 2
_EMBEDDING = "embedding:"
_AN_EMBEDDING = re.compile(r"(?<=\s)embedding:")
_ESCAPED = {"\0\1": ")", "\0\2": "("}


class _Reader(NamedTuple):
    files: Callable[[dict], tuple[Path | None, ...]]
    build: Callable[..., Tokenizer | None]
    reads_well: int
    past_it: str
    reads: tuple[str, ...] = ()


_built = LoadedModels()


class _Unreadable(Exception):
    pass


@dataclass(frozen=True)
class PromptReading:
    reads_well: int
    past_it: str
    weighted: bool
    tokenizer: Tokenizer

    def tokens(self, text: str) -> int:
        return sum(len(group) for group in self._groups(text))

    def pieces(self, text: str) -> list[tuple[int, int]]:
        if self.past_it != READ_IN_PIECES:
            return [(0, self.tokens(text))]
        starts, counts = [0], [0]
        for group in self._groups(text):
            splits = len(group) >= _CLIP_PHRASE_TOO_SHORT_TO_SPLIT
            left = group
            while left:
                if counts[-1] + len(left) <= _CLIP_PIECE:
                    counts[-1] += len(left)
                    left = []
                    continue
                if splits:
                    room = _CLIP_PIECE - counts[-1]
                    counts[-1] += room
                    left = left[room:]
                starts.append(_opening_brackets_before(text, left[0]))
                counts.append(0)
        return list(zip(starts, counts, strict=True))

    def flow(self, texts: list[str], *, start: int = 0, caret: tuple[int, int] | None = None
             ) -> tuple[list[str], tuple[int, int] | None]:
        return flowed(texts, self.tokens, limit=self.reads_well, start=start, caret=caret)

    def boxes_of(self, text: str) -> list[str]:
        if self.past_it != READ_IN_PIECES:
            return [unboxed(text)]
        return self.flow(prompt_boxes(text))[0]

    def past_limit_at(self, text: str) -> int | None:
        if self.past_it == READ_IN_PIECES:
            return None
        starts = [start for group in self._groups(text) for start in group]
        return starts[self.reads_well] if len(starts) > self.reads_well else None

    def _groups(self, text: str) -> list[list[int]]:
        if not self.weighted:
            return [self._token_starts(text, list(range(len(text))))]
        escaped = text.replace("\\)", "\0\1").replace("\\(", "\0\2")
        groups = []
        for segment, start in _weighted_segments(escaped, 0):
            plain, places = _unescaped(segment, start)
            for word, at in _words(plain):
                groups.append(self._token_starts(word, places[at:at + len(word)]))
        return [group for group in groups if group]

    def _token_starts(self, text: str, places: list[int]) -> list[int]:
        return [places[start] for start, _end in
                self.tokenizer.encode(text, add_special_tokens=False).offsets]


def prompt_reading(workflow_name: str, params: dict, key: str) -> PromptReading | None:
    name = _reader_of(WORKFLOW_REGISTRY.get(workflow_name), key)
    found = _reader_named(name, params)
    if found is None:
        return None
    reader, tokenizer = found
    return PromptReading(reader.reads_well, reader.past_it,
                         name not in READING_WEIGHT_MARKS_AS_WORDS, tokenizer)


def boxed_as_typed(workflow_name: str, params: dict, key: str, text: str) -> str:
    reading = prompt_reading(workflow_name, params, key)
    return text if reading is None else BOX_BREAK.join(reading.boxes_of(text))


def _what_readings_hang_on(workflow_name: str, params: dict) -> tuple:
    workflow = WORKFLOW_REGISTRY.get(workflow_name)
    names = sorted({name for key in (*_TEXT_ENCODER_PROMPTS, *AUDIO_PROMPT_KEYS)
                    if (name := _reader_of(workflow, key)) in _READERS})
    return (workflow_name, config.COMFYUI_DIR, os.environ.get("HF_HOME"),
            os.environ.get("HF_HUB_CACHE"),
            *((name, *(params.get(read) for read in _READERS[name].reads)) for name in names))


_readings_found: dict[tuple, dict[str, PromptReading | None]] = {}


def prompt_readings(workflow_name: str, params: dict) -> dict[str, PromptReading | None]:
    hangs_on = _what_readings_hang_on(workflow_name, params)
    if hangs_on in _readings_found:
        return _readings_found[hangs_on]
    keys = (*_TEXT_ENCODER_PROMPTS, *AUDIO_PROMPT_KEYS)
    readings = {key: prompt_reading(workflow_name, params, key) for key in keys}
    workflow = WORKFLOW_REGISTRY.get(workflow_name)
    if all(readings[key] is not None for key in keys if _reader_of(workflow, key) in _READERS):
        _readings_found[hangs_on] = readings
    return readings


def read_ahead() -> threading.Thread:
    return start_daemon_thread(target=_read_every_reader, name="prompt readers read ahead")


def _read_every_reader() -> None:
    for name, workflow in WORKFLOW_REGISTRY.items():
        prompt_readings(name, workflow.default_params())


def _reader_of(workflow, key: str) -> str | None:
    if workflow is None or not workflow.generates_here:
        return None
    if key in AUDIO_PROMPT_KEYS:
        return CLAP
    return workflow.text_reader if key in _TEXT_ENCODER_PROMPTS else None


def _reader_named(name: str | None, params: dict) -> tuple[_Reader, Tokenizer] | None:
    reader = _READERS.get(name)
    if reader is None:
        return None
    files = reader.files(params)
    try:
        return reader, _built.take((name, *files), lambda: _read(reader, files))
    except _Unreadable:
        return None


def _read(reader: _Reader, files: tuple[Path | None, ...]) -> Tokenizer:
    tokenizer = (reader.build(*files) if all(path is not None and path.is_file() for path in files)
                 else None)
    if tokenizer is None:
        raise _Unreadable
    return tokenizer


def _opening_brackets_before(text: str, position: int) -> int:
    while position > 0 and text[position - 1] == "(" and not text[:position - 1].endswith("\\"):
        position -= 1
    return position


def _weighted_segments(string: str, offset: int) -> list[tuple[str, int]]:
    segments = []
    for item, start in _bracketed(string, offset):
        if item.startswith("(") and item.endswith(")"):
            inner = item[1:-1]
            colon = inner.rfind(":")
            if colon > 0:
                try:
                    float(inner[colon + 1:])
                    inner = inner[:colon]
                except ValueError:
                    pass
            segments += _weighted_segments(inner, start + 1)
        else:
            segments.append((item, start))
    return segments


def _bracketed(string: str, offset: int) -> list[tuple[str, int]]:
    items, current, start, depth = [], "", offset, 0
    for index, char in enumerate(string, start=offset):
        if char == "(" and depth == 0:
            if current:
                items.append((current, start))
            current, start = "(", index
        elif char == ")" and depth == 1:
            items.append((current + ")", start))
            current = ""
        else:
            if not current:
                start = index
            current += char
        depth += {"(": 1, ")": -1}.get(char, 0)
    if current:
        items.append((current, start))
    return items


def _unescaped(segment: str, start: int) -> tuple[str, list[int]]:
    plain, places, index = [], [], 0
    while index < len(segment):
        pair = segment[index:index + 2]
        plain.append(_ESCAPED.get(pair, segment[index]))
        places.append(start + index)
        index += 2 if pair in _ESCAPED else 1
    return "".join(plain), places


def _words(plain: str) -> list[tuple[str, int]]:
    bounds = [0, *(found.start() for found in _AN_EMBEDDING.finditer(plain)), len(plain)]
    return [(plain[at:end], at) for at, end in pairwise(bounds)
            if plain[at:end] and not plain[at:end].startswith(_EMBEDDING)]


def _shipped_with_comfyui(*parts: str) -> Path:
    return config.COMFYUI_DIR.joinpath("comfy", *parts)


def _vocab_and_merges(folder: Path) -> tuple[Path, Path]:
    return folder / "vocab.json", folder / "merges.txt"


def _clip_tokenizer(vocab: Path, merges: Path) -> Tokenizer:
    words, pairs = models.BPE.read_file(str(vocab), str(merges))
    tokenizer = Tokenizer(models.BPE(words, pairs, unk_token="<|endoftext|>",
                                     continuing_subword_prefix="", end_of_word_suffix="</w>",
                                     fuse_unk=False))
    tokenizer.normalizer = normalizers.Sequence([
        normalizers.NFC(), normalizers.Replace(Regex(r"\s+"), " "), normalizers.Lowercase()])
    tokenizer.pre_tokenizer = pre_tokenizers.Sequence([
        pre_tokenizers.Split(_CLIP_WORDS, behavior="removed", invert=True),
        pre_tokenizers.ByteLevel(add_prefix_space=False)])
    return tokenizer


def _qwen(vocab: Path, merges: Path) -> Tokenizer:
    words, pairs = models.BPE.read_file(str(vocab), str(merges))
    tokenizer = Tokenizer(models.BPE(words, pairs, continuing_subword_prefix="",
                                     end_of_word_suffix="", fuse_unk=False))
    tokenizer.normalizer = normalizers.NFC()
    tokenizer.pre_tokenizer = pre_tokenizers.Sequence([
        pre_tokenizers.Split(_QWEN_WORDS, behavior="isolated", invert=False),
        pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False)])
    return tokenizer


def _from_file(path: Path) -> Tokenizer:
    return Tokenizer.from_file(str(path))


def _text_encoder_file(name) -> Path | None:
    if not name:
        return None
    relative = Path(*PureWindowsPath(str(name)).parts)
    folders = [config.COMFYUI_DIR / "models" / folder for folder in ("text_encoders", "clip")]
    return next((folder / relative for folder in folders if (folder / relative).is_file()), None)


def _gemma4(encoder: Path) -> Tokenizer | None:
    written = _kept_in(encoder, "tokenizer_json")
    return None if written is None else Tokenizer.from_str(written.decode("utf-8"))


def _umt5(encoder: Path) -> Tokenizer | None:
    proto = _kept_in(encoder, "spiece_model")
    if proto is None:
        return None
    pieces, unknown, charsmap = [], 0, b""
    for number, value in _proto_fields(proto):
        if number == _MODEL_PIECES:
            text, score, kind = _spiece_piece(value)
            if kind == _SPIECE_UNKNOWN:
                unknown = len(pieces)
            pieces.append((text, score))
        elif number == _MODEL_NORMALIZER:
            charsmap = dict(_proto_fields(value)).get(_NORMALIZER_CHARSMAP, b"")
    tokenizer = Tokenizer(models.Unigram(pieces, unknown, False))
    steps = [normalizers.Precompiled(charsmap)] if charsmap else []
    tokenizer.normalizer = normalizers.Sequence([*steps, normalizers.Replace(Regex(" {2,}"), " ")])
    tokenizer.pre_tokenizer = pre_tokenizers.Metaspace(replacement="▁",
                                                       prepend_scheme="always")
    return tokenizer


def _kept_in(encoder: Path, tensor: str) -> bytes | None:
    with encoder.open("rb") as handle:
        (size,) = struct.unpack("<Q", handle.read(8))
        entry = json.loads(handle.read(size)).get(tensor)
        if entry is None:
            return None
        start, end = entry["data_offsets"]
        handle.seek(8 + size + start)
        return handle.read(end - start)


def _spiece_piece(proto: bytes) -> tuple[str, float, int]:
    fields = dict(_proto_fields(proto))
    score = struct.unpack("<f", fields[_PIECE_SCORE])[0] if _PIECE_SCORE in fields else 0.0
    return fields.get(_PIECE_TEXT, b"").decode("utf-8"), score, fields.get(_PIECE_KIND, 1)


def _proto_fields(data: bytes) -> list[tuple[int, object]]:
    fields, at = [], 0
    while at < len(data):
        key, at = _varint(data, at)
        number, wire = key >> 3, key & 7
        if wire == _WIRE_VARINT:
            value, at = _varint(data, at)
        elif wire == _WIRE_FIXED64:
            value, at = data[at:at + 8], at + 8
        elif wire == _WIRE_BYTES:
            length, at = _varint(data, at)
            value, at = data[at:at + length], at + length
        else:
            value, at = data[at:at + 4], at + 4
        fields.append((number, value))
    return fields


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
        shift += 7


def _hub_file(repo: str, name: str) -> Path | None:
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    folder = Path(os.environ.get("HF_HUB_CACHE") or home / "hub") / f"models--{repo.replace('/', '--')}"
    try:
        revision = (folder / "refs" / "main").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return folder / "snapshots" / revision / name


_READERS = {
    CLIP: _Reader(lambda _params: _vocab_and_merges(_shipped_with_comfyui("sd1_tokenizer")),
                  _clip_tokenizer, _CLIP_PIECE, READ_IN_PIECES),
    T5: _Reader(lambda _params: (_shipped_with_comfyui("text_encoders", "t5_tokenizer",
                                                         "tokenizer.json"),),
                _from_file, 511, READ_WHOLE),
    QWEN3VL: _Reader(lambda _params: _vocab_and_merges(
        _shipped_with_comfyui("text_encoders", "qwen25_tokenizer")),
        _qwen, 507, READ_WHOLE),
    UMT5: _Reader(lambda params: (_text_encoder_file(params.get("clip_name")),),
                  _umt5, 511, READ_WHOLE, reads=("clip_name",)),
    GEMMA4: _Reader(lambda params: (_text_encoder_file(params.get("clip_name")),),
                    _gemma4, 1023, READ_WHOLE, reads=("clip_name",)),
    CLAP: _Reader(lambda _params: (_hub_file("laion/larger_clap_general", "tokenizer.json"),),
                   _from_file, 76, CUT_OFF),
}
