#!/usr/bin/env python3
"""Run the Cube skill checks through the Claude Agent SDK.

Loads the plugin folders under src/cube/plugins as plugins, so a skill has to
load on its own description, and scores each conversation against the checks in
skill_checks.py. Cube tools are stubbed (skill_stubs.py): no warehouse, no
student data.

Unlike run_eval_cc.py this runner turns on three built-in tools (Skill, Read,
Write), sends scripted follow-up turns, and puts KTAF's organization
instructions in the system prompt. It keeps the rest of that runner's
isolation: no repo instructions, no ambient MCP servers, an empty working
folder per conversation.

Run it in your own terminal, where `claude` is on PATH and logged in:

    unset ANTHROPIC_API_KEY
    uv run --with claude-agent-sdk --with pyyaml python \
        src/cube/mcp/eval/run_skill_eval.py --smoke --org-instructions <file>

See README.md, "Skill checks".
"""

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import arms as arms_mod  # noqa: E402
import skill_checks  # noqa: E402
import skill_stubs  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parents[3]
PLUGINS_DIR = REPO_ROOT / "src" / "cube" / "plugins"
TRIAL_PLUGIN = REPO_ROOT / "tests" / "cube" / "fixtures" / "trial-plugin"
PROMPTS = EVAL_DIR / "prompts_skills.yaml"
DEFAULT_OUT = EVAL_DIR / "out" / "results_skills.jsonl"
DEFAULT_MODEL = "sonnet"
DEFAULT_REPS = 3
DEFAULT_CONCURRENCY = 4
MAX_TURNS = 20
MAX_MCP_OUTPUT_TOKENS = "100000"
BUILTIN_TOOLS = ["Skill", "Read", "Write"]
CUBE_TOOLS = ["mcp__cube__meta", "mcp__cube__load", "mcp__cube__sql"]
TRIAL_MARKER = "PLUGIN-LOADED-7Q"
ATTENDANCE_SKILL = "cube-attendance-enrollment"

# Repo plugins each setup loads. cube_no_attendance loads a copy of ktaf-cube
# with one skill folder removed; cube_kda adds the plugin at --kda-path.
SETUPS: dict[str, list[str]] = {
    "none": [],
    "cube": ["ktaf-cube"],
    "cube_no_attendance": ["ktaf-cube"],
    "cube_log": ["ktaf-cube", "ktaf-cube-session-log"],
    "cube_kda": ["ktaf-cube"],
}


def read_org_instructions(path: Path | None) -> str:
    """Return the organization instructions text, or stop naming the flag."""
    if path is None or not path.is_file():
        raise SystemExit(
            "--org-instructions must name a local file holding KTAF's"
            f" organization instructions (got {path}). It is not committed."
        )
    return path.read_text(encoding="utf-8")


def _is_plugin(path: Path) -> bool:
    return (path / ".claude-plugin" / "plugin.json").is_file()


def plugin_paths(setup: str, *, kda_path: Path | None, workdir: Path) -> list[Path]:
    """Plugin folders to load for a setup. Stops before any model call when a
    folder is missing."""
    if setup not in SETUPS:
        raise SystemExit(f"unknown setup {setup!r}; choose from {sorted(SETUPS)}")
    if setup == "cube_kda" and (kda_path is None or not _is_plugin(kda_path)):
        raise SystemExit(
            "--kda-path must name a local ktaf-data-analysis plugin folder"
            f" (one holding .claude-plugin/plugin.json); got {kda_path}"
        )
    paths = []
    for name in SETUPS[setup]:
        src = PLUGINS_DIR / name
        if not _is_plugin(src):
            raise SystemExit(f"setup {setup!r} needs the plugin at {src}")
        paths.append(src)
    if setup == "cube_no_attendance":
        copy = workdir / "ktaf-cube"
        shutil.copytree(paths[0], copy)
        shutil.rmtree(copy / "skills" / ATTENDANCE_SKILL, ignore_errors=True)
        paths = [copy]
    if setup == "cube_kda" and kda_path is not None:
        paths.append(kda_path)
    return paths


def skill_names(tool_calls: list[dict[str, Any]]) -> list[str]:
    """Skills loaded by a list of tool calls, without any plugin prefix."""
    return [
        str(c.get("input", {}).get("skill", "")).split(":")[-1]
        for c in tool_calls
        if c.get("name") == "Skill"
    ]


def build_system_prompt(org_instructions: str, server: Any, mode: str) -> Any:
    text = org_instructions.strip() + "\n\n" + (server.mcp.instructions or "")
    if mode == "preset":
        return {"type": "preset", "preset": "claude_code", "append": text}
    return text


async def run_conversation(
    *,
    model: str,
    system_prompt: Any,
    sdk_server: Any,
    plugins: list[Path],
    turns: list[str],
    files: dict[str, str],
) -> dict[str, Any]:
    """Run one scripted conversation in an empty folder and record each turn."""
    # trunk-ignore(pyright/reportMissingImports): claude-agent-sdk is a runtime --with dep
    from claude_agent_sdk import (
        AssistantMessage,
        ClaudeAgentOptions,
        ClaudeSDKClient,
        ResultMessage,
        TextBlock,
        ToolUseBlock,
    )

    cwd = Path(tempfile.mkdtemp(prefix="cube-skill-eval-"))
    for name, content in files.items():
        (cwd / name).write_text(content, encoding="utf-8")
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=system_prompt,
        mcp_servers={"cube": sdk_server},
        plugins=[{"type": "local", "path": str(p)} for p in plugins],
        tools=BUILTIN_TOOLS,
        allowed_tools=[*BUILTIN_TOOLS, *CUBE_TOOLS],
        strict_mcp_config=True,  # no project .mcp.json, no live connectors
        setting_sources=[],  # no CLAUDE.md, no settings.json
        permission_mode="bypassPermissions",
        max_turns=MAX_TURNS,
        cwd=str(cwd),
        # Two views' catalog entries in one meta call pass the default cap on
        # an MCP tool result, and the model has no tool to read a spilled one.
        env={"MAX_MCP_OUTPUT_TOKENS": MAX_MCP_OUTPUT_TOKENS},
    )
    record: dict[str, Any] = {
        "turns": [],
        "error": None,
        "subtype": None,
        "cost_usd": None,
    }
    try:
        async with ClaudeSDKClient(options) as client:
            for prompt in turns:
                calls: list[dict[str, Any]] = []
                text: list[str] = []
                await client.query(prompt)
                async for message in client.receive_response():
                    if isinstance(message, AssistantMessage):
                        for block in message.content:
                            if isinstance(block, ToolUseBlock):
                                calls.append({"name": block.name, "input": block.input})
                            elif isinstance(block, TextBlock):
                                text.append(block.text)
                    elif isinstance(message, ResultMessage):
                        record["subtype"] = message.subtype
                        record["cost_usd"] = message.total_cost_usd
                record["turns"].append(
                    {
                        "text": "\n".join(text),
                        "skills": skill_names(calls),
                        "tool_calls": [c["name"] for c in calls],
                        "load_queries": [
                            c["input"].get("query")
                            for c in calls
                            if c["name"].endswith("__load")
                        ],
                        "files_written": [
                            str(c["input"].get("file_path", ""))
                            for c in calls
                            if c["name"] == "Write"
                        ],
                        # Kept so a person can read a document the answer
                        # was written to; the working folder is deleted.
                        "file_contents": {
                            str(c["input"].get("file_path", "")): str(
                                c["input"].get("content", "")
                            )
                            for c in calls
                            if c["name"] == "Write"
                        },
                    }
                )
                if record["subtype"] != "success":
                    break
    except Exception as exc:  # noqa: BLE001 - record, don't crash the sweep
        record["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    return record


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--setups", nargs="+", default=None, choices=sorted(SETUPS))
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--reps", type=int, default=DEFAULT_REPS)
    p.add_argument("--org-instructions", type=Path, default=None)
    p.add_argument("--kda-path", type=Path, default=None)
    p.add_argument("--question-ids", nargs="+", default=None)
    p.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument(
        "--system-prompt-mode",
        choices=["plain", "preset"],
        default="plain",
        help="preset appends to the claude_code preset; use it if skills do"
        " not load under a plain system prompt",
    )
    p.add_argument("--dry-run", action="store_true", help="no model calls")
    p.add_argument("--smoke", action="store_true", help="1 trial conversation")
    return p.parse_args()


_META_SCHEMA = {
    "type": "object",
    "properties": {
        "views": {"type": "array", "items": {"type": "string"}},
        "force_refresh": {"type": "boolean"},
    },
}
_QUERY_SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "object"}},
    "required": ["query"],
}


def build_sdk_server(server: Any, stub: str, catalog: dict[str, Any]) -> Any:
    """In-process Cube tools for one stub. Descriptions are the real server's."""
    # trunk-ignore(pyright/reportMissingImports): claude-agent-sdk is a runtime --with dep
    from claude_agent_sdk import create_sdk_mcp_server, tool

    arm = arms_mod.build_arms(server)["B_descriptions"]
    desc = {t["name"]: t["description"] for t in arm["tools"]}

    def _result(payload: Any) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": json.dumps(payload)}]}

    @tool("meta", desc["meta"], _META_SCHEMA)
    async def meta_tool(args: dict[str, Any]) -> dict[str, Any]:
        views = args.get("views")
        if not views:
            return _result(skill_stubs.catalog_index(catalog))
        return _result(skill_stubs.stub_meta(views, catalog))

    @tool("load", desc["load"], _QUERY_SCHEMA)
    async def load_tool(args: dict[str, Any]) -> dict[str, Any]:
        return _result(skill_stubs.stub_load(args.get("query"), stub))

    @tool("sql", desc["sql"], _QUERY_SCHEMA)
    async def sql_tool(_args: dict[str, Any]) -> dict[str, Any]:
        return _result({"sql": {"sql": ["SELECT 1 -- stubbed", []]}})

    return create_sdk_mcp_server(
        name="cube", version="1.0.0", tools=[meta_tool, load_tool, sql_tool]
    )


def load_questions(ids: list[str] | None) -> list[dict[str, Any]]:
    import yaml

    questions = yaml.safe_load(PROMPTS.read_text(encoding="utf-8"))
    if ids:
        unknown = set(ids) - {q["id"] for q in questions}
        if unknown:
            raise SystemExit(f"unknown question ids: {sorted(unknown)}")
        questions = [q for q in questions if q["id"] in ids]
    return questions


def default_setups(*, kda_path: Path | None) -> list[str]:
    """Every setup whose inputs were given: plugin setups need the ktaf-cube
    folder, and cube_kda also needs --kda-path."""
    setups = ["none"]
    if _is_plugin(PLUGINS_DIR / "ktaf-cube"):
        setups += ["cube", "cube_no_attendance"]
        if _is_plugin(PLUGINS_DIR / "ktaf-cube-session-log"):
            setups.append("cube_log")
        if kda_path is not None:
            setups.append("cube_kda")
    return setups


def plan_runs(
    setups: list[str], questions: list[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    return {s: [q for q in questions if s in q["setups"]] for s in setups}


def dry_run(plan: dict[str, list[dict[str, Any]]], paths: dict[str, list[Path]]):
    for setup, questions in plan.items():
        print(f"setup {setup}: {len(questions)} questions")
        print(f"  plugins: {[str(p) for p in paths[setup]] or 'none'}")
        for q in questions:
            print(f"  {q['id']}")


async def sweep(
    args: argparse.Namespace,
    plan: dict[str, list[dict[str, Any]]],
    paths: dict[str, list[Path]],
    server: Any,
    system_prompt: Any,
) -> list[dict[str, Any]]:
    stubs = {q.get("stub", "default") for qs in plan.values() for q in qs}
    catalog = arms_mod.load_full_meta()
    sdk_servers = {s: build_sdk_server(server, s, catalog) for s in stubs}
    gate = asyncio.Semaphore(args.concurrency)
    records: list[dict[str, Any]] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)

    async def one(setup: str, q: dict[str, Any], rep: int, sink: Any) -> None:
        async with gate:
            record = await run_conversation(
                model=args.model,
                system_prompt=system_prompt,
                sdk_server=sdk_servers[q.get("stub", "default")],
                plugins=paths[setup],
                turns=q["turns"],
                files=q.get("files") or {},
            )
        record.update(setup=setup, question_id=q["id"], rep=rep, model=args.model)
        record["scores"] = skill_checks.score(q, record)
        records.append(record)
        sink.write(json.dumps(record) + "\n")
        sink.flush()
        print(f"done {setup} {q['id']} run {rep}", file=sys.stderr)

    with args.out.open("w", encoding="utf-8") as sink:
        await asyncio.gather(
            *(
                one(setup, q, rep, sink)
                for setup, questions in plan.items()
                for q in questions
                for rep in range(args.reps)
            )
        )
    return records


def smoke(args: argparse.Namespace, server: Any, system_prompt: Any) -> None:
    """One conversation with the trial plugin: proves a plugin skill loads
    under this runner's isolation."""
    record = asyncio.run(
        run_conversation(
            model=args.model,
            system_prompt=system_prompt,
            sdk_server=build_sdk_server(server, "default", arms_mod.META_STUB),
            plugins=[TRIAL_PLUGIN],
            turns=["Give me the trial marker."],
            files={},
        )
    )
    print(json.dumps(record, indent=2))
    turn = record["turns"][0] if record["turns"] else {"skills": [], "text": ""}
    if "trial-marker" in turn["skills"] and TRIAL_MARKER in turn["text"]:
        print("smoke passed: the trial-marker skill loaded from the plugin")
        return
    raise SystemExit(
        "smoke FAILED: the trial-marker skill did not load. Rerun with"
        " --system-prompt-mode preset; if that fails too, a plugin cannot"
        " load under this runner."
    )


def main() -> None:
    args = parse_args()
    questions = load_questions(args.question_ids)
    setups = args.setups or default_setups(kda_path=args.kda_path)
    plan = plan_runs(setups, questions)
    workdir = Path(tempfile.mkdtemp(prefix="cube-skill-plugins-"))
    try:
        paths = {
            s: plugin_paths(s, kda_path=args.kda_path, workdir=workdir) for s in setups
        }
        if args.dry_run:
            dry_run(plan, paths)
            return
        org = read_org_instructions(args.org_instructions)
        server = arms_mod.load_server()
        system_prompt = build_system_prompt(org, server, args.system_prompt_mode)
        if args.smoke:
            smoke(args, server, system_prompt)
            return
        records = asyncio.run(sweep(args, plan, paths, server, system_prompt))
        print(skill_checks.format_report(records))
        print(f"\nrecords: {args.out}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
