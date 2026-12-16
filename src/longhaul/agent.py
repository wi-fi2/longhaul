"""The coding agent as a graph (think -> act -> [handoff] -> think), with every harness feature behind a switch.

The four study configurations differ only in `Features`; the model, the prompt, the tools, the
turn limit and the context size are the same for all of them.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from typing import Protocol

from . import gates
from .budget import Budget
from .effects import OpLog
from .graph import END, Context, Graph, Runner
from .handoff import HandoffNote, estimate_tokens, should_reset
from .llm import Completion
from .tools import SPECS, ToolError, Workspace


@dataclass(frozen=True)
class Features:
    gates: bool = False  # syntax gate on edits, test gate on finish
    handoff: bool = False  # context reset with a structured note (otherwise: drop the oldest turns)
    budget: bool = False  # token and wall-clock budgets in durable state
    interrupts: bool = False  # destructive tools wait for a human
    oplog: bool = False  # intent/receipt log for side effects, memoised model calls
    durable: bool = False  # checkpoints in a SQLite file (otherwise in memory)


CONFIGS = {
    "bare": Features(),
    "gates": Features(gates=True),
    "handoff": Features(gates=True, handoff=True),
    "full": Features(gates=True, handoff=True, budget=True, interrupts=True, oplog=True, durable=True),
}


@dataclass(frozen=True)
class Settings:
    context_tokens: int = 4000  # the window every configuration works within
    max_turns: int = 16  # model calls per run, in every configuration
    observation_chars: int = 2500
    seed: int = 0
    normalize_test_output: bool = True  # strip pytest timings and object addresses; False reproduces the study's observations
    budget: Budget = field(default_factory=lambda: Budget(max_tokens=100_000, max_seconds=1800))


@dataclass
class AgentState:
    goal: str
    messages: list = field(default_factory=list)
    action: dict | None = None
    status: str = "running"  # running | finished | turn_limit | budget
    stop_reason: str = ""
    summary: str = ""
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    done: list = field(default_factory=list)
    failing_tests: list = field(default_factory=list)
    last_plan: str = ""
    resets: int = 0  # context resets (handoff) or truncations (otherwise)
    window_start: int = 2  # first message kept by the truncating baseline (0 and 1 are system and task)
    gate_rejections: int = 0
    parse_errors: int = 0
    interrupts: int = 0
    replayed_ops: int = 0


class Policy(Protocol):
    def complete(self, messages: list[dict], *, turn: int, seed: int | None) -> Completion: ...


SYSTEM = """You are fixing bugs in a small Python repository. Work one step at a time.

Reply with one short sentence saying what you will do next, then exactly one tool call in this form:

<tool name="read_file">
<path>shop/money.py</path>
</tool>

A tool without arguments is written <tool name="run_tests"></tool>. Arguments go in tags named
after them. Text inside the tags is used exactly as written, so copy code
exactly, with its indentation, and without the line numbers read_file shows.

Tools:
{tools}

Example edit:

<tool name="replace_in_file">
<path>shop/example.py</path>
<old>
    return a - b
</old>
<new>
    return a + b
</new>
</tool>

Read a file before you edit it. Do not edit anything under tests/. Call finish when the tests pass."""


def system_prompt() -> str:
    tools = "\n".join(f"- {s.name}({', '.join(s.args)}): {s.doc}" for s in SPECS.values())
    return SYSTEM.format(tools=tools)


_TOOL = re.compile(r'<tool\s+name\s*=\s*["\']?([A-Za-z_]+)["\']?\s*(?:/>|>(.*?)(?:</tool>|$))', re.S)
_ARG = re.compile(r"<([a-z_]+)>(.*?)</\1>", re.S)
_FENCE = re.compile(r"^```[a-zA-Z]*\n(.*?)\n?```$", re.S)


def parse_action(text: str) -> dict:
    """{'tool', 'args', 'plan'} or {'error', 'plan'}. Strips one newline at each end of an argument."""
    match = _TOOL.search(text)
    if not match:
        return {"error": 'no tool call found; end your reply with <tool name="...">...</tool>', "plan": text.strip()[:500]}
    args = {}
    for arg in _ARG.finditer(match.group(2) or ""):
        value = arg.group(2)
        value = value[1:] if value.startswith("\n") else value
        value = value[:-1] if value.endswith("\n") else value
        fenced = _FENCE.match(value.strip("\n"))
        args[arg.group(1)] = fenced.group(1) + ("\n" if value.endswith("\n") else "") if fenced else value
    return {"tool": match.group(1), "args": args, "plan": text[: match.start()].strip()[:500]}


def render_call(tool: str, args: dict, plan: str = "") -> str:
    """The reply format, written out; the scripted policy speaks it too."""

    def block(name: str, value: str) -> str:
        return f"<{name}>{value}</{name}>" if "\n" not in value else f"<{name}>\n{value}\n</{name}>"

    body = "\n".join(block(k, v) for k, v in args.items())
    return f'{plan}\n\n<tool name="{tool}">\n{body}\n</tool>'.strip()


def _window(messages: list[dict], start: int, limit: int) -> int:
    """The no-strategy baseline: keep the system prompt and the task, drop the oldest turns.

    `messages` is [system, task, turns...] and `start` the index of the first turn still kept.
    Past the limit, turns are dropped until the window is at half of it, so the kept prefix stays
    the same for several turns and the server's prompt cache keeps working.
    """
    start = max(start, 2)
    if estimate_tokens(messages[:2] + messages[start:]) <= limit:
        return start
    while start < len(messages) - 1 and estimate_tokens(messages[:2] + messages[start:]) > limit // 2:
        start += 2
    return start


def _describe_edit(tool: str, args: dict) -> str:
    """One line for the handoff note's list of what was done."""

    def first(text: str) -> str:
        line = next((x.strip() for x in text.splitlines() if x.strip()), "")
        return line[:60] + ("..." if len(line) > 60 else "")

    if tool == "replace_in_file":
        return f"edited {args['path']}: `{first(args['old'])}` -> `{first(args['new'])}`"
    return {
        "write_file": f"rewrote {args['path']}",
        "append_file": f"appended to {args['path']}",
        "delete_file": f"deleted {args['path']}",
    }[tool]


class GateRejected(ToolError):
    pass


def build(features: Features, settings: Settings, policy: Policy, workspace: Workspace, store, *, tracer=None) -> Runner[AgentState]:
    system = {"role": "system", "content": system_prompt()}

    def think(state: AgentState, ctx: Context) -> dict:
        t0 = time.monotonic()
        if state.turns >= settings.max_turns:
            return {"status": "turn_limit", "stop_reason": f"{settings.max_turns} turns", "action": None}
        if features.budget:
            spent = settings.budget.exhausted(state.input_tokens + state.output_tokens, state.seconds, state.turns)
            if spent:
                return {"status": "budget", "stop_reason": f"budget: {spent}", "action": None}
        messages, window_start = [system, *state.messages], state.window_start
        if not features.handoff:
            window_start = _window(messages, window_start, settings.context_tokens)
            messages = messages[:2] + messages[window_start:]
        seed = settings.seed * 1000 + state.turns
        oplog = OpLog(ctx.store, ctx.run_id, features.oplog)

        def call() -> dict:
            # The span ends as soon as the reply arrives, so tokens of a call lost to a crash still reach the trace.
            with ctx.tracer.span("chat", {"gen_ai.operation.name": "chat", "longhaul.turn": state.turns}) as span:
                reply = policy.complete(messages, turn=state.turns, seed=seed)
                span.set("gen_ai.usage.input_tokens", reply.input_tokens)
                span.set("gen_ai.usage.output_tokens", reply.output_tokens)
            return asdict(reply)

        done, replayed = oplog.memo(f"s{ctx.step}:llm", "llm", {"turn": state.turns}, call, step=ctx.step, crash_point="after_llm")
        action = parse_action(done["text"])
        return {
            "messages": [*state.messages, {"role": "assistant", "content": done["text"]}],
            "action": action,
            "turns": state.turns + 1,
            "input_tokens": state.input_tokens + done["input_tokens"],
            "output_tokens": state.output_tokens + done["output_tokens"],
            "last_plan": action["plan"] or state.last_plan,
            "parse_errors": state.parse_errors + ("error" in action),
            "replayed_ops": state.replayed_ops + replayed,
            "window_start": window_start,
            "resets": state.resets + (window_start != state.window_start),
            "seconds": state.seconds + time.monotonic() - t0,
        }

    def act(state: AgentState, ctx: Context) -> dict:
        t0 = time.monotonic()
        action, upd = state.action or {}, {}
        oplog = OpLog(ctx.store, ctx.run_id, features.oplog)
        tool, args = action.get("tool"), action.get("args", {})
        spec = SPECS.get(tool or "")
        with ctx.tracer.span("execute_tool", {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool}) as span:
            if "error" in action:
                obs = f"Error: {action['error']}"
            elif spec is None:
                obs = f"Error: unknown tool {tool!r}. Tools: {', '.join(SPECS)}"
            elif not (check := gates.schema(args, {a: str for a in spec.args})).ok:
                obs = f"Error: {tool}: {check.detail}"
            else:
                obs, upd = _run_tool(state, ctx, spec.name, args, oplog)
            span.set("longhaul.observation_chars", len(obs))
        if len(obs) > settings.observation_chars:
            obs = obs[: settings.observation_chars] + f"\n... ({len(obs) - settings.observation_chars} more characters cut)"
        messages = [*state.messages, {"role": "user", "content": f"Observation:\n{obs}"}]
        return {**upd, "messages": messages, "seconds": state.seconds + time.monotonic() - t0}

    def _run_tool(state: AgentState, ctx: Context, tool: str, args: dict, oplog: OpLog) -> tuple[str, dict]:
        upd: dict = {}
        if SPECS[tool].destructive and features.interrupts:
            answer = ctx.interrupt({"tool": tool, "args": args, "step": ctx.step})
            upd["interrupts"] = state.interrupts + 1
            if not (isinstance(answer, dict) and answer.get("approve")):
                return f"Not done: a human declined {tool}({args.get('path', '')}).", upd
        try:
            if tool == "finish":
                if not features.gates:
                    return "Finished.", {**upd, "status": "finished", "summary": args["summary"]}
                run = _tests(oplog, ctx, "gate")
                if run["ok"]:
                    return "Finished: the tests pass.", {**upd, "status": "finished", "summary": args["summary"]}
                return (
                    f"finish was rejected: the tests still fail.\n{run['summary']}",
                    {**upd, "gate_rejections": state.gate_rejections + 1, "failing_tests": run["failing"]},
                )
            if tool == "run_tests":
                run = _tests(oplog, ctx, "tests")
                return run["summary"], {
                    **upd,
                    "failing_tests": run["failing"],
                    "done": [*state.done, f"ran the tests: {len(run['failing'])} failing"],
                }
            if tool in ("list_files", "read_file"):
                fn = workspace.list_files if tool == "list_files" else lambda: workspace.read_file(args["path"])
                out, _ = oplog.memo(f"s{ctx.step}:{tool}", tool, args, fn, step=ctx.step)
                return out, upd
            return _write(state, ctx, tool, args, oplog, upd)
        except GateRejected as exc:
            return f"Edit rejected: {exc}", {**upd, "gate_rejections": state.gate_rejections + 1}
        except ToolError as exc:
            return f"Error: {exc}", upd

    def _tests(oplog: OpLog, ctx: Context, name: str) -> dict:
        out, _ = oplog.memo(f"s{ctx.step}:{name}", "run_tests", {}, lambda: asdict(workspace.run_tests()), step=ctx.step)
        return out

    def _write(state: AgentState, ctx: Context, tool: str, args: dict, oplog: OpLog, upd: dict) -> tuple[str, dict]:
        def gated_plan() -> dict:
            plan = workspace.plan_write(tool, args)
            if features.gates and plan["content"] is not None and plan["path"].endswith(".py"):
                check = gates.python_syntax(plan["content"], plan["path"])
                if not check.ok:
                    raise GateRejected(f"it would leave a syntax error ({check.detail}); the file is unchanged")
            return plan

        if features.oplog:
            result, replayed = oplog.effect(f"s{ctx.step}:{tool}", tool, args, gated_plan, workspace.apply_plan, step=ctx.step)
        else:
            result, replayed = oplog.effect(
                f"s{ctx.step}:{tool}",
                tool,
                args,
                lambda: (gated_plan(), args)[1],
                lambda a, key: workspace.apply_direct(tool, a, key),
                step=ctx.step,
            )
        upd["replayed_ops"] = state.replayed_ops + replayed
        if not result["ok"]:
            return f"Error: {result['output']}", upd
        return result["output"], {**upd, "done": [*state.done, _describe_edit(tool, args)]}

    def handoff(state: AgentState, ctx: Context) -> dict:
        note = HandoffNote(state.goal, state.done, state.failing_tests, state.last_plan, state.resets + 1)
        return {"messages": [{"role": "user", "content": note.render()}], "resets": state.resets + 1}

    def after_act(state: AgentState) -> str:
        if state.status != "running":
            return END
        if features.handoff and should_reset([system, *state.messages], settings.context_tokens):
            return "handoff"
        return "think"

    graph = Graph(AgentState)
    graph.add_node("think", think).add_node("act", act).add_node("handoff", handoff).set_entry("think")
    graph.add_conditional_edges("think", lambda s: END if s.status != "running" else "act", {"act", END})
    graph.add_conditional_edges("act", after_act, {"think", "handoff", END})
    graph.add_edge("handoff", "think")
    return graph.compile(store, max_steps=4 * settings.max_turns + 10, tracer=tracer)


def initial_state(goal: str) -> AgentState:
    return AgentState(goal=goal, messages=[{"role": "user", "content": goal + "\n\nStart by running the tests."}])


def context_size(state: AgentState) -> int:
    return estimate_tokens([{"role": "system", "content": system_prompt()}, *state.messages])
