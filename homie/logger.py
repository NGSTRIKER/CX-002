"""JSONL trace logger for HOMIE reasoning, tool calls, and network decisions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TraceLogger:
    """Appends structured JSONL events for post-run analysis."""

    def __init__(self, logs_dir: Path, run_name: str | None = None) -> None:
        self.logs_dir = logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"{run_name or 'homie'}_{stamp}.jsonl"
        self.log_path = self.logs_dir / filename

    def log(self, event_type: str, **data: Any) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event_type,
            **data,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
