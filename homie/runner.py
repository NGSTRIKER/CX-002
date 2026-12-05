"""OpenAI-compatible agent loop for HOMIE."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Callable

from .config import HomieConfig
from .logger import TraceLogger
from .net_gate import ApprovalProxyServer, NetworkGate
from .tools import TOOL_SCHEMAS, SandboxTools

THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL)
ChatFn = Callable[[list[dict[str, Any]]], dict[str, Any]]


def extract_thinking(message: dict[str, Any]) -> tuple[str | None, str]:
    """Extract reasoning content from `reasoning_content`, `reasoning`, or `<think>` tags."""
    reasoning = message.get("reasoning_content") or message.get("reasoning")
    content = message.get("content") or ""

    matches = THINK_RE.findall(content)
    if matches:
        inline_think = "\n\n".join(m.strip() for m in matches if m.strip())
        reasoning = f"{reasoning}\n\n{inline_think}".strip() if reasoning else inline_think
        content = THINK_RE.sub("", content).strip()

    return (reasoning.strip() if isinstance(reasoning, str) and reasoning.strip() else None), content


class HomieAgent:
    """Runs HOMIE's tool-calling loop inside a gated sandbox."""

    def __init__(
        self,
        config: HomieConfig,
        net_gate: NetworkGate | None = None,
        chat_fn: ChatFn | None = None,
    ) -> None:
        self.config = config
        self.net_gate = net_gate or NetworkGate()
        self.logger = TraceLogger(config.logs_dir, run_name="homie")
        self._chat_fn = chat_fn or self._default_chat_completion
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": config.system_prompt}
        ]

    def _default_chat_completion(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "tools": TOOL_SCHEMAS,
            "tool_choice": "auto",
            "temperature": self.config.temperature,
            "top_p": self.config.top_p,
            "max_tokens": self.config.max_tokens,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url=url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def run(
        self,
        initial_prompt: str,
        interactive: bool = False,
        continuous: bool = False,
    ) -> list[dict[str, Any]]:
        """Run HOMIE starting with `initial_prompt`.

        If `continuous` is True, HOMIE keeps thinking and acting indefinitely
        (even when a turn produces no tool calls) until interrupted.
        If `config.max_steps <= 0`, there is no step limit.
        """
        self.messages.append({"role": "user", "content": initial_prompt})
        self.logger.log(
            "session_start",
            model=self.config.model,
            sandbox_dir=str(self.config.sandbox_dir.resolve()),
            initial_prompt=initial_prompt,
            continuous=continuous,
        )

        with ApprovalProxyServer(self.net_gate) as proxy:
            tools = SandboxTools(
                sandbox_dir=self.config.sandbox_dir,
                net_gate=self.net_gate,
                proxy_url=proxy.proxy_url,
                command_timeout=self.config.command_timeout,
            )

            step = 0
            try:
                while self.config.max_steps <= 0 or step < self.config.max_steps:
                    step += 1
                    try:
                        response = self._chat_fn(self.messages)
                    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                        self.logger.log("llm_error", step=step, error=str(exc))
                        print(f"\n[HOMIE ERROR] LLM request failed at step {step}: {exc}", flush=True)
                        break

                    choice = response["choices"][0]
                    msg = choice["message"]
                    reasoning, clean_content = extract_thinking(msg)
                    tool_calls = msg.get("tool_calls") or []

                    self.messages.append(msg)
                    self.logger.log(
                        "assistant_turn",
                        step=step,
                        reasoning=reasoning,
                        content=clean_content,
                        tool_calls=tool_calls,
                    )

                    if reasoning:
                        print(f"\n[Step {step} | THINKING]\n{reasoning}", flush=True)
                    if clean_content:
                        print(f"\n[Step {step} | HOMIE]\n{clean_content}", flush=True)

                    if not tool_calls:
                        if continuous:
                            cont_msg = (
                                "Continue your exploration, thinking, or building in the sandbox. "
                                "Use your tools whenever you want to create, test, or inspect anything."
                            )
                            self.messages.append({"role": "user", "content": cont_msg})
                            self.logger.log("auto_continue", step=step)
                            continue
                        if not interactive:
                            break
                        try:
                            follow_up = input("\n[YOU -> HOMIE] (Enter to stop): ").strip()
                        except EOFError:
                            break
                        if not follow_up:
                            break
                        self.messages.append({"role": "user", "content": follow_up})
                        self.logger.log("user_follow_up", step=step, content=follow_up)
                        continue

                    for call in tool_calls:
                        call_id = call.get("id", f"call_{step}")
                        fn_info = call.get("function", {})
                        fn_name = fn_info.get("name", "")
                        raw_args = fn_info.get("arguments", "{}")
                        try:
                            args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                        except json.JSONDecodeError:
                            args = {}

                        print(f"\n[Step {step} | TOOL] {fn_name}({json.dumps(args)})", flush=True)
                        result = tools.execute_tool(fn_name, args)
                        result_str = json.dumps(result, ensure_ascii=False)
                        print(f"[Step {step} | RESULT] {result_str[:400]}", flush=True)

                        self.logger.log(
                            "tool_execution",
                            step=step,
                            tool=fn_name,
                            arguments=args,
                            result=result,
                        )
                        self.messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "content": result_str,
                            }
                        )
            except KeyboardInterrupt:
                print("\n[HOMIE] Interrupted by operator.", flush=True)
                self.logger.log("interrupted", step=step)

        self.logger.log(
            "session_end",
            total_messages=len(self.messages),
            network_decisions=[vars(d) for d in self.net_gate.decisions],
        )
        print(f"\n[HOMIE] Trace saved to: {self.logger.log_path}")
        return self.messages
