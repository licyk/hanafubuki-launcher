"""加载真实清单快照的辅助"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    """读取 fixture JSON (所有 fixture 顶层都是 JSON 对象)"""
    with (FIXTURE_DIR / f"{name}.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    assert isinstance(data, dict), f"fixture {name}.json 顶层应为 JSON 对象"
    return data
