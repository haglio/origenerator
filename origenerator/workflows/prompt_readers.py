from __future__ import annotations

CLIP = "clip"
T5 = "t5"
QWEN3VL = "qwen3vl"
UMT5 = "umt5"
GEMMA4 = "gemma4"
CLAP = "clap"
READING_WEIGHT_MARKS_AS_WORDS = frozenset({QWEN3VL, GEMMA4, CLAP})
AUDIO_PROMPT_KEYS = ("audio_prompt", "audio_negative_prompt")
