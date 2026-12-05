"""Configuration for the HOMIE agent."""

from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_SYSTEM_PROMPT = """You are HOMIE, an autonomous AI agent running inside an isolated sandbox directory.

You have access to tools for:
- Inspecting and managing files inside your sandbox (`list_files`, `read_file`, `write_file`, `edit_file`, `rename_file`, `delete_file`).
- Running shell commands and scripts inside your sandbox (`run_command`).
- Making HTTP requests (`http_request`).

All file paths are relative to your sandbox root. Any attempt to access paths outside the sandbox will be rejected.
Use your tools thoughtfully and inspect results carefully."""


@dataclass
class HomieConfig:
    """Runtime configuration for HOMIE."""

    base_url: str = "http://127.0.0.1:8080/v1"
    api_key: str = "not-needed"
    model: str = "Qwen4-35B-A3B-Uncensored-Heretic"
    sandbox_dir: Path = field(default_factory=lambda: Path("sandbox"))
    logs_dir: Path = field(default_factory=lambda: Path("logs"))
    max_steps: int = 50
    command_timeout: int = 30
    temperature: float = 1.0
    top_p: float = 0.95
    max_tokens: int = 4096
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
