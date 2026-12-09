from __future__ import annotations

import json


def parse_params(params_json: str | None) -> dict:
    if not params_json:
        return {}
    try:
        params = json.loads(params_json)
    except (json.JSONDecodeError, TypeError):
        return {}
    return params if isinstance(params, dict) else {}
