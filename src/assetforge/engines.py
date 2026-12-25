"""Game-engine routes: how each installed engine's live MCP is turned on, and
the registration snippet for every agent host.

Read-only, like provider detection: nothing here writes another tool's
configuration or starts an editor server. `assetforge engine-check` is the
only place AssetForge launches an engine, in a throwaway project under the
temporary folder.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

ENGINES = ("unreal", "unity", "godot")

UNREAL_ENDPOINT = "http://127.0.0.1:8000/mcp"
UNREAL_MCP_WARNING = ("the server has no authentication, so any local program can call it while the editor runs, and its ShellToolset runs "
                      "programs and PowerShell commands. To take that one away, put +BlockedNames=ShellToolset under "
                      "[/Script/ToolsetRegistry.ToolsetRegistrySettings] in the project's Config/DefaultGame.ini; the other toolsets stay")
GODOT_MCP_PACKAGE = "@coding-solo/godot-mcp@0.1.1"
GODOT_MCP_WARNING = (f"npm's newest {GODOT_MCP_PACKAGE} runs any script a caller names as a node type (add_node with res://x.gd); "
                     "`assetforge tool-setup godot-mcp` builds the commit that refuses it, and this route then uses that build")
# Unity's own command line tool; upstreams.json `unity-cli` records the tested value.
UNITY_CLI_VERSION = "1.4.0"
# Unity-MCP's CLI and plugin share one version line; upstreams.json `unity-mcp-cli`
# records the tested value.
UNITY_MCP_VERSION = "2.2.0"
UNITY_MCP_CLI = f"unity-mcp-cli@{UNITY_MCP_VERSION}"
UNITY_MCP_INSTALL = f"npx -y {UNITY_MCP_CLI} install-plugin <project> --plugin-version {UNITY_MCP_VERSION}"

# Agent hosts that read the same JSON entry: {"mcpServers": {name: {...}}}.
JSON_HOSTS = {
    "claude": "~/.claude.json (project entry) or `claude mcp add`",
    "antigravity": "~/.gemini/config/mcp_config.json",
    "kimi": "~/.kimi-code/mcp.json",
    "generic": "any MCP host that reads mcpServers JSON",
}


_REAL_GODOT: dict[str, str] = {}


def real_godot(path: str) -> str:
    """The Godot executable behind a .cmd or .bat launcher, asked from Godot itself.

    godot-mcp starts GODOT_PATH without a shell, and Windows cannot start a .cmd that way: every call then fails or,
    worse, reports success with nothing done. Any other path is returned as it is."""
    if not str(path).lower().endswith((".cmd", ".bat")):
        return str(path)
    if path in _REAL_GODOT:
        return _REAL_GODOT[path]
    from .util import run

    with tempfile.TemporaryDirectory(prefix="assetforge-godot-") as tmp:
        script = Path(tmp) / "where.gd"
        script.write_text('extends SceneTree\nfunc _init():\n\tprint("ASSETFORGE_EXE=", OS.get_executable_path())\n\tquit()\n', encoding="utf-8")
        said = run([path, "--headless", "--path", tmp, "--script", str(script)], timeout=60)
    for line in (said.get("stdout") or "").splitlines():
        found = line.partition("ASSETFORGE_EXE=")[2].strip()
        if found and Path(found).is_file():
            _REAL_GODOT[path] = str(Path(found))
            return _REAL_GODOT[path]
    return str(path)


# UE 5.9 ships its own MCP server; a 5.7 project has none, and this plugin (MIT) brings one any MCP host can use.
UNREAL_CLAUDE = {
    "name": "unrealclaude",
    "kind": "stdio",
    "command": "node",
    "args": ["<project>/Plugins/UnrealClaude/Resources/mcp-bridge/index.js"],
    "env": {"UNREAL_MCP_URL": "http://localhost:3000"},
    "server": "UnrealClaude 1.5.1 (Natfii/UnrealClaude, MIT): editor plugin plus a Node MCP bridge, for Unreal Engine 5.7",
    "when": "the project is on Unreal 5.7, which has no built-in MCP server; on 5.9 use unreal-mcp",
    "starts": "build it once for your engine (RunUAT BuildPlugin on UnrealClaude.uplugin), copy the result to <project>/Plugins/UnrealClaude, "
              "run `npm install` in Resources/mcp-bridge, open the project",
    "parked": "its editor server on localhost:3000 has no authentication: any local program can drive the open editor; "
              "running a script still asks in the editor. Not tested by AssetForge",
}


# The third-party server that was the first route before Unity shipped its own.
UNITY_MCP = {
    "name": "unity-mcp",
    "kind": "stdio",
    "command": "{project}\\Library\\mcp-server\\win-x64\\gamedev-mcp-server.exe",
    "args": ["port={unity_port}", "plugin-timeout={unity_timeout_ms}", "client-transport=stdio", "authorization=none"],
    "server": f"Unity-MCP {UNITY_MCP_VERSION} (IvanMurzak/Unity-MCP): live Unity editor control, one server per project",
    "when": "a project already uses it, or needs one of its extra tools",
    "starts": f"the Unity package downloads the server into the project's Library/mcp-server on first editor load; "
              f"install with `{UNITY_MCP_INSTALL}`, open the "
              f"project in Unity once, then Window > AI Game Dev: Connection Custom, Transport stdio",
    "config": "<project>\\UserSettings\\AI-Game-Developer-Config.json holds the project's port and timeout",
    "parked": "per project by construction: the executable exists only inside a Unity project that installed the package",
}


def route(engine_id: str, provider: dict | None = None) -> dict:
    """The live-control route for one engine, resolved against what detection found."""
    provider = provider or {}
    details = provider.get("details") or {}
    if engine_id == "unreal":
        mcp = details.get("mcp") or {}
        return {
            "name": "unreal-mcp",
            "kind": "http",
            "transport": "streamable-http",
            "url": mcp.get("endpoint") or UNREAL_ENDPOINT,
            "server": "Unreal MCP (built into Unreal Engine 5.9; Experimental): plugins ModelContextProtocol + AllToolsets",
            "installed": bool(mcp.get("installed")),
            "toolsets": bool(mcp.get("toolsets")),
            "live": bool(mcp.get("live")),
            "starts": "with the editor (Auto Start Server is on by default); console `ModelContextProtocol.StartServer [port]`; "
                      "flags -ModelContextProtocolStartServer, -ModelContextProtocolPort=N",
            "config": "Editor Preferences > Agentic Workflows > Model Context Protocol > Generate Client Config "
                      "(Claude Code, Codex, Cursor, Gemini, VS Code, All); console `ModelContextProtocol.GenerateClientConfig <Client>`",
            "acp": "Unreal Assistant panel (Window > Unreal Assistant) runs Claude Code, Codex, Cursor, OpenCode or a custom "
                   "Agent Client Protocol (ACP) agent and connects it to Unreal MCP without a config file "
                   "(npm adapters @agentclientprotocol/claude-agent-acp, @agentclientprotocol/codex-acp)",
            "parked": "nothing is registered in any chat until an Unreal project is in use; the server lives inside the "
                      "editor on loopback 127.0.0.1:8000",
            "warning": UNREAL_MCP_WARNING,
            "alternatives": [UNREAL_CLAUDE],
        }
    if engine_id == "godot":
        from . import checkouts

        path = provider.get("path")
        godot = real_godot(str(path)) if path else "<path to Godot executable>"
        built = checkouts.installed("godot-mcp")
        out = {
            "name": "godot-mcp",
            "kind": "stdio",
            "command": "node" if built else "npx",
            "args": [str(built)] if built else ["-y", GODOT_MCP_PACKAGE],
            "env": {"GODOT_PATH": godot},
            "server": f"Godot MCP ({'godot-mcp ' + checkouts.GODOT_MCP.version if built else GODOT_MCP_PACKAGE}): runs a Godot project, "
                      "edits scenes, captures runtime errors",
            "installed": bool(built),
            "live": None,
            "env_set": bool((details.get("mcp") or {}).get("env_set")),
            "starts": "on first call from the agent host" + ("" if built else "; npx fetches the pinned package"),
            "parked": "the snippet carries GODOT_PATH; nothing else to set" if path else "needs GODOT_PATH set to the Godot executable",
        }
        if not built:
            out["warning"] = GODOT_MCP_WARNING
        return out
    if engine_id == "unity":
        cli = (details.get("mcp") or {}).get("cli")
        return {
            "name": "unity",
            "kind": "stdio",
            "command": cli or "unity",
            "args": ["mcp", "--tool-groups"],
            "server": f"Unity CLI (`unity mcp`, tested {UNITY_CLI_VERSION}): Unity's own MCP server; it drives an open editor through the "
                      "project's com.unity.pipeline package",
            "installed": bool(cli),
            "live": None,
            "starts": "`unity pipeline install --project-path <project>` adds the package once, then open the project in the editor; "
                      "the agent host starts `unity mcp` itself",
            "config": "`unity mcp configure <client>` writes the entry (`--list` names the clients, `--dry-run` only shows it, "
                      "`--project-path <project>` pins one project)",
            "parked": "add `--exclude-annotations destructive` to the args to hide what Unity marks as destructive, running C# among it",
            "alternatives": [UNITY_MCP],
        }
    raise KeyError(f"unknown engine {engine_id!r}; known: {', '.join(ENGINES)}")


def summary(engine_id: str, provider: dict | None = None) -> str | None:
    """One line for `brief`: where the engine's live MCP lives."""
    provider = provider or {}
    if engine_id == "unreal":
        mcp = (provider.get("details") or {}).get("mcp") or {}
        return (mcp.get("endpoint") or UNREAL_ENDPOINT) if mcp.get("installed") else None
    if engine_id == "godot":
        from . import checkouts

        return "godot-mcp " + (checkouts.GODOT_MCP.version if checkouts.installed("godot-mcp") else
                               "through npx; run `assetforge tool-setup godot-mcp` for the safe build")
    if engine_id == "unity":
        return "`unity mcp` (Unity CLI) after `unity pipeline install --project-path <project>`"
    return None


def _server_entry(server: dict) -> dict:
    if server["kind"] == "http":
        return {"type": "http", "url": server["url"]}
    entry: dict = {"command": server["command"], "args": list(server.get("args") or [])}
    if server.get("env"):
        entry["env"] = dict(server["env"])
    return entry


def _shell(text: str) -> str:
    """One argument as PowerShell, cmd and POSIX shells all read it (no value here holds a quote or a dollar sign)."""
    return f'"{text}"' if any(char in text for char in " ()&;<>{}\\") else text


def config_snippets(server: dict) -> dict:
    """The same server written for every agent host AssetForge knows."""
    name = server["name"]
    entry = _server_entry(server)
    toml = [f"[mcp_servers.{name}]"]
    if server["kind"] == "http":
        toml.append(f"url = {json.dumps(server['url'])}")
        claude = f"claude mcp add --transport http {name} {server['url']}"
        hermes = f"mcp_servers:\n  {name}:\n    url: {server['url']}\n"
    else:
        toml.append(f"command = {json.dumps(server['command'])}")
        toml.append(f"args = {json.dumps(server.get('args') or [])}")
        env = server.get("env") or {}
        if env:
            toml += ["", f"[mcp_servers.{name}.env]", *(f"{key} = {json.dumps(value)}" for key, value in env.items())]
        # The name comes first: `-e` takes every value up to the next option, so it would swallow a name behind it.
        claude = " ".join(["claude mcp add", name, *(f"-e {_shell(f'{key}={value}')}" for key, value in env.items()), "--",
                           *(_shell(part) for part in (server["command"], *(server.get("args") or [])))])
        hermes = (f"mcp_servers:\n  {name}:\n    command: {json.dumps(server['command'])}\n"
                  f"    args: {json.dumps(server.get('args') or [])}\n")
        if server.get("env"):
            hermes += "    env:\n" + "".join(f"      {key}: {json.dumps(value)}\n" for key, value in server["env"].items())
    return {
        "json": {"mcpServers": {name: entry}},
        "json_hosts": JSON_HOSTS,
        "codex_toml": "\n".join(toml) + "\n",
        "grok_toml": "\n".join(toml) + "\n",
        "claude_cli": claude + "\n",
        "hermes_yaml": hermes,
    }


def snippets_for(engine_id: str, provider: dict | None = None) -> dict:
    server = route(engine_id, provider)
    out = {"engine": engine_id, "name": server["name"], "server": server["server"], "turn_on": server["starts"],
           "parked": server.get("parked")}
    for key in ("acp", "config", "warning"):
        if server.get(key):
            out[key] = server[key]
    out.update(config_snippets(server))
    if server.get("alternatives"):
        out["alternatives"] = [{**{key: other[key] for key in ("name", "server", "when", "parked", "config") if other.get(key)}, "turn_on": other["starts"],
                                **config_snippets(other)} for other in server["alternatives"]]
    return out


def render(engine_id: str, provider: dict | None = None) -> str:
    """Human-readable registration snippets for one engine, in one copyable block per host."""
    snippets = snippets_for(engine_id, provider)
    version = (provider or {}).get("version")
    title = f"{engine_id.capitalize()} {version}" if version else engine_id.capitalize()
    lines = [f"# {title}: {snippets['name']} — {snippets['server']}",
             f"# turn on: {snippets['turn_on']}",
             f"# parked: {snippets['parked']}"]
    if snippets.get("config"):
        lines.append(f"# config: {snippets['config']}")
    if snippets.get("acp"):
        lines.append(f"# ACP: {snippets['acp']}")
    if snippets.get("warning"):
        lines.append(f"# WARNING: {snippets['warning']}")
    lines += _blocks(snippets)
    for other in snippets.get("alternatives") or []:
        lines += [f"# Alternative: {other['name']} — {other['server']}", f"# use it when: {other['when']}",
                  f"# turn on: {other['turn_on']}", f"# parked: {other['parked']}", *_blocks(other)]
    return "\n".join(lines)


def _blocks(snippets: dict) -> list[str]:
    return ["", "# Claude Code, Antigravity (~/.gemini/config/mcp_config.json), Kimi (~/.kimi-code/mcp.json), generic JSON",
              json.dumps(snippets["json"], indent=2), "",
              "# Codex (~/.codex/config.toml) and Grok (~/.grok/config.toml)", snippets["codex_toml"].rstrip(), "",
              "# Claude Code CLI", snippets["claude_cli"].rstrip(), "",
              "# Hermes (config.yaml)", snippets["hermes_yaml"].rstrip(), ""]


def payload(project=None, engine: str | None = None, refresh: bool = False) -> dict:
    """Every engine (or one) with its live-MCP route. Read-only."""
    from . import providers

    if engine is not None and engine not in ENGINES:
        raise KeyError(engine)
    wanted = [engine] if engine else list(ENGINES)
    items = {item["id"]: item for item in providers.detect_cached(project, refresh=refresh)}
    rows = []
    for engine_id in wanted:
        provider = items.get(engine_id) or providers.get(engine_id, project)
        resolved = route(engine_id, provider)
        keys = ("name", "kind", "transport", "url", "command", "args", "env", "server", "installed",
                "toolsets", "live", "starts", "config", "acp", "parked", "warning", "alternatives")
        rows.append({
            "id": engine_id,
            "title": provider.get("title") or engine_id,
            "available": bool(provider.get("available")),
            "version": provider.get("version"),
            "path": provider.get("path"),
            "reason": provider.get("reason") or "",
            "import_check": bool(provider.get("available")),
            "mcp": {key: resolved[key] for key in keys if resolved.get(key) is not None},
        })
    return {
        "schema": 1,
        "engines": rows,
        "note": "Read-only: AssetForge detects engines and prints how to turn each MCP on; it never writes another "
                "tool's config or starts an editor server. Snippets: `assetforge engines --engine <id> --print-config`.",
    }
