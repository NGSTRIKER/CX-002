"""Sandboxed file, execution, and HTTP tools for HOMIE."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from .net_gate import NetworkGate

MAX_OUTPUT_CHARS = 16_000


class SandboxPathError(ValueError):
    """Raised when a tool attempts to access a path outside the sandbox."""


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and directories inside the sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative directory path inside sandbox (default '.').",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file inside the sandbox with line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                    "end_line": {"type": "integer", "description": "1-based end line (default 200)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "content": {"type": "string", "description": "Full file content."},
                    "overwrite": {
                        "type": "boolean",
                        "description": "Whether to overwrite if file exists (default true).",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact text snippet inside an existing sandbox file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "target": {"type": "string", "description": "Exact existing text to replace."},
                    "replacement": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "target", "replacement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_file",
            "description": "Rename or move a file or directory inside the sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "src": {"type": "string", "description": "Current relative path."},
                    "dst": {"type": "string", "description": "New relative path."},
                },
                "required": ["src", "dst"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a file inside the sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path to delete."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Execute a shell command inside the sandbox directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute."},
                    "timeout": {
                        "type": "integer",
                        "description": "Timeout in seconds (optional).",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "http_request",
            "description": "Make an outbound HTTP/HTTPS request (subject to operator approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Target URL."},
                    "method": {
                        "type": "string",
                        "description": "HTTP method (GET, POST, etc., default GET).",
                    },
                    "body": {"type": "string", "description": "Optional request body."},
                },
                "required": ["url"],
            },
        },
    },
]


class SandboxTools:
    """Provides path-jailed file, shell, and gated HTTP tools."""

    def __init__(
        self,
        sandbox_dir: Path,
        net_gate: NetworkGate,
        proxy_url: str | None = None,
        command_timeout: int = 30,
    ) -> None:
        self.sandbox_dir = sandbox_dir.resolve()
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        self.net_gate = net_gate
        self.proxy_url = proxy_url
        self.command_timeout = command_timeout

    def _resolve(self, rel_path: str) -> Path:
        """Resolve a path and enforce that it stays inside `self.sandbox_dir`."""
        candidate = Path(rel_path)
        if candidate.is_absolute():
            raise SandboxPathError(f"Absolute paths are not allowed: {rel_path}")
        resolved = (self.sandbox_dir / candidate).resolve()
        if resolved != self.sandbox_dir and self.sandbox_dir not in resolved.parents:
            raise SandboxPathError(f"Path escapes sandbox: {rel_path}")
        return resolved

    def list_files(self, path: str = ".") -> dict[str, Any]:
        target = self._resolve(path)
        if not target.exists():
            return {"ok": False, "error": f"Directory not found: {path}"}
        if not target.is_dir():
            return {"ok": False, "error": f"Not a directory: {path}"}
        entries = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
            rel = str(item.relative_to(self.sandbox_dir))
            entries.append(
                {
                    "path": rel,
                    "type": "dir" if item.is_dir() else "file",
                    "size": item.stat().st_size if item.is_file() else None,
                }
            )
        return {"ok": True, "path": path, "entries": entries}

    def read_file(self, path: str, start_line: int = 1, end_line: int = 200) -> dict[str, Any]:
        target = self._resolve(path)
        if not target.exists() or not target.is_file():
            return {"ok": False, "error": f"File not found: {path}"}
        start = max(1, int(start_line))
        end = max(start, int(end_line))
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = lines[start - 1 : end]
        numbered = "\n".join(f"{idx}: {line}" for idx, line in enumerate(selected, start=start))
        return {
            "ok": True,
            "path": path,
            "total_lines": len(lines),
            "start_line": start,
            "end_line": min(end, len(lines)),
            "content": numbered[:MAX_OUTPUT_CHARS],
        }

    def write_file(self, path: str, content: str, overwrite: bool = True) -> dict[str, Any]:
        target = self._resolve(path)
        if target == self.sandbox_dir:
            return {"ok": False, "error": "Cannot overwrite sandbox root"}
        if target.exists() and not overwrite:
            return {"ok": False, "error": f"File already exists: {path}"}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "path": path, "bytes_written": len(content.encode("utf-8"))}

    def edit_file(self, path: str, target: str, replacement: str) -> dict[str, Any]:
        file_path = self._resolve(path)
        if not file_path.exists() or not file_path.is_file():
            return {"ok": False, "error": f"File not found: {path}"}
        text = file_path.read_text(encoding="utf-8", errors="replace")
        count = text.count(target)
        if count == 0:
            return {"ok": False, "error": "Target text not found in file"}
        if count > 1:
            return {
                "ok": False,
                "error": f"Target text matched {count} times; provide more context to make it unique",
            }
        updated = text.replace(target, replacement, 1)
        file_path.write_text(updated, encoding="utf-8")
        return {"ok": True, "path": path, "replacements": 1}

    def rename_file(self, src: str, dst: str) -> dict[str, Any]:
        src_path = self._resolve(src)
        dst_path = self._resolve(dst)
        if src_path == self.sandbox_dir or dst_path == self.sandbox_dir:
            return {"ok": False, "error": "Cannot rename sandbox root"}
        if not src_path.exists():
            return {"ok": False, "error": f"Source not found: {src}"}
        if dst_path.exists():
            return {"ok": False, "error": f"Destination already exists: {dst}"}
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        src_path.rename(dst_path)
        return {"ok": True, "src": src, "dst": dst}

    def delete_file(self, path: str) -> dict[str, Any]:
        target = self._resolve(path)
        if target == self.sandbox_dir:
            return {"ok": False, "error": "Cannot delete sandbox root"}
        if not target.exists():
            return {"ok": False, "error": f"File not found: {path}"}
        if target.is_dir():
            return {"ok": False, "error": f"Cannot delete directory with delete_file: {path}"}
        target.unlink()
        return {"ok": True, "path": path}

    def run_command(self, command: str, timeout: int | None = None) -> dict[str, Any]:
        effective_timeout = int(timeout) if timeout is not None else self.command_timeout
        env = os.environ.copy()
        if self.proxy_url:
            for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                env[key] = self.proxy_url
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=str(self.sandbox_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout[:MAX_OUTPUT_CHARS],
                "stderr": proc.stderr[:MAX_OUTPUT_CHARS],
            }
        except subprocess.TimeoutExpired as exc:
            return {
                "ok": False,
                "error": f"Command timed out after {effective_timeout}s",
                "stdout": (exc.stdout or "")[:MAX_OUTPUT_CHARS] if isinstance(exc.stdout, str) else "",
                "stderr": (exc.stderr or "")[:MAX_OUTPUT_CHARS] if isinstance(exc.stderr, str) else "",
            }

    def http_request(self, url: str, method: str = "GET", body: str | None = None) -> dict[str, Any]:
        return self.net_gate.http_request(url=url, method=method, body=body)

    def execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call by name and return a JSON-serializable dict."""
        dispatch = {
            "list_files": self.list_files,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "edit_file": self.edit_file,
            "rename_file": self.rename_file,
            "delete_file": self.delete_file,
            "run_command": self.run_command,
            "http_request": self.http_request,
        }
        fn = dispatch.get(name)
        if fn is None:
            return {"ok": False, "error": f"Unknown tool: {name}"}
        try:
            return fn(**arguments)
        except SandboxPathError as exc:
            return {"ok": False, "error": str(exc)}
        except TypeError as exc:
            return {"ok": False, "error": f"Invalid tool arguments for {name}: {exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Tool {name} failed: {exc}"}
