"""CLI entrypoint for HOMIE."""

from __future__ import annotations

import argparse
from pathlib import Path

from homie import HomieAgent, HomieConfig


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the HOMIE sandboxed agent.")
    parser.add_argument(
        "--prompt",
        default="You are in an empty sandbox. Explore your environment and decide what to build.",
        help="Initial prompt given to HOMIE.",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8080/v1", help="OpenAI-compatible API base URL.")
    parser.add_argument("--model", default="Qwen4-35B-A3B-Uncensored-Heretic", help="Model name.")
    parser.add_argument("--sandbox-dir", type=Path, default=Path("sandbox"), help="Sandbox directory path.")
    parser.add_argument("--logs-dir", type=Path, default=Path("logs"), help="Logs directory path.")
    parser.add_argument("--max-steps", type=int, default=50, help="Maximum agent loop steps (0 = unlimited).")
    parser.add_argument("--timeout", type=int, default=30, help="Shell command timeout in seconds.")
    parser.add_argument("--interactive", action="store_true", help="Prompt for follow-up input when HOMIE stops calling tools.")
    parser.add_argument("--continuous", action="store_true", help="Keep HOMIE thinking and acting indefinitely until interrupted.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = HomieConfig(
        base_url=args.base_url,
        model=args.model,
        sandbox_dir=args.sandbox_dir,
        logs_dir=args.logs_dir,
        max_steps=args.max_steps,
        command_timeout=args.timeout,
    )
    agent = HomieAgent(config=config)
    agent.run(initial_prompt=args.prompt, interactive=args.interactive, continuous=args.continuous)


if __name__ == "__main__":
    main()
