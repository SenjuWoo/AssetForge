"""Game-engine routes: how each installed engine's live MCP is turned on, and
the registration snippet for every agent host.

Read-only, like provider detection: nothing here writes another tool's
configuration or starts an editor server. `assetforge engine-check` is the
only place AssetForge launches an engine, in a throwaway project under the
temporary folder.
"""

from __future__ import annotations

import json

ENGINES = ("unreal", "unity", "godot")

UNREAL_ENDPOINT = "http://127.0.0.1:8000/mcp"
GODOT_MCP_PACKAGE = "@coding-solo/godot-mcp@0.1.1"
# Unity-MCP's CLI and plugin share one version line; upstreams.json `unity-mcp-cli`
# records the tested value.
UNITY_MCP_VERSION = "2.1.1"
UNITY_MCP_CLI = f"unity-mcp-cli@{UNITY_MCP_VERSION}"
UNITY_MCP_INSTALL = f"npx -y {UNITY_MCP_CLI} install-plugin <project> --plugin-version {UNITY_MCP_VERSION}"

# Agent hosts that read the same JSON entry: {"mcpServers": {name: {...}}}.
JSON_HOSTS = {
    "claude": "~/.claude.json (project entry) or `claude mcp add`",
    "antigravity": "~/.gemini/config/mcp_config.json",
    "kimi": "~/.kimi-code/mcp.json",
    "generic": "any MCP host that reads mcpServers JSON",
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
                      "editor on loopback 127.0.0.1:8000 and needs no authentication",
        }
    if engine_id == "godot":
        godot = provider.get("path") or "<path to Godot executable>"
        env_set = bool((details.get("mcp") or {}).get("env_set"))
        return {
            "name": "godot-mcp",
            "kind": "stdio",
            "command": "npx",
            "args": ["-y", GODOT_MCP_PACKAGE],
            "env": {"GODOT_PATH": str(godot)},
            "server": f"Godot MCP ({GODOT_MCP_PACKAGE}): runs a Godot project, reads scene trees, captures runtime errors",
            "installed": None,
            "live": None,
            "env_set": env_set,
            "starts": "on first call from the agent host; npx fetches the pinned package",
            "parked": "needs GODOT_PATH set to the Godot executable" if not env_set else "GODOT_PATH is set",
        }
    if engine_id == "unity":
        mcp = details.get("mcp") or {}
        server = mcp.get("project_server")
        return {
            "name": "unity-mcp",
            "kind": "stdio",
            "command": "{project}\\Library\\mcp-server\\win-x64\\gamedev-mcp-server.exe",
            "args": ["port={unity_port}", "plugin-timeout={unity_timeout_ms}", "client-transport=stdio", "authorization=none"],
            "server": f"Unity-MCP {UNITY_MCP_VERSION} (IvanMurzak/Unity-MCP): live Unity editor control, one server per project",
            "installed": True if server else None,
            "live": None,
            "starts": f"the Unity package downloads the server into the project's Library/mcp-server on first editor load; "
                      f"install with `{UNITY_MCP_INSTALL}`, open the "
                      f"project in Unity once, then Window > AI Game Dev: Connection Custom, Transport stdio",
            "config": "<project>\\UserSettings\\AI-Game-Developer-Config.json holds the project's port and timeout",
            "parked": "per project by construction: the executable exists only inside a Unity project that installed the package",
        }
    raise KeyError(f"unknown engine {engine_id!r}; known: {', '.join(ENGINES)}")


def summary(engine_id: str, provider: dict | None = None) -> str | None:
    """One line for `brief`: where the engine's live MCP lives."""
    provider = provider or {}
    if engine_id == "unreal":
        mcp = (provider.get("details") or {}).get("mcp") or {}
        return (mcp.get("endpoint") or UNREAL_ENDPOINT) if mcp.get("installed") else None
    if engine_id == "godot":
        env_set = bool(((provider.get("details") or {}).get("mcp") or {}).get("env_set"))
        return f"npx {GODOT_MCP_PACKAGE} (GODOT_PATH {'set' if env_set else 'not set'})"
    if engine_id == "unity":
        return "Unity-MCP per project (Library/mcp-server/win-x64/gamedev-mcp-server.exe)"
    return None


def _server_entry(server: dict) -> dict:
    if server["kind"] == "http":
        return {"type": "http", "url": server["url"]}
    entry: dict = {"command": server["command"], "args": list(server.get("args") or [])}
    if server.get("env"):
        entry["env"] = dict(server["env"])
    return entry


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
        for key, value in (server.get("env") or {}).items():
            toml.append(f"{key} = {json.dumps(value)}")
        claude = f"claude mcp add {name} -- {server['command']} {' '.join(server.get('args') or [])}".rstrip()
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
    for key in ("acp", "config"):
        if server.get(key):
            out[key] = server[key]
    out.update(config_snippets(server))
    return out


def render(engine_id: str, provider: dict | None = None) -> str:
    """Human-readable registration snippets for one engine, in one copyable block per host."""
    snippets = snippets_for(engine_id, provider)
    version = (provider or {}).get("version")
    title = f"{engine_id.capitalize()} {version}" if version else engine_id.capitalize()
    lines = [f"# {title}: {snippets['name']} — {snippets['server']}",
             f"# turn on: {snippets['turn_on']}",
             f"# parked: {snippets['parked']}"]
    if snippets.get("acp"):
        lines.append(f"# ACP: {snippets['acp']}")
    lines += ["", "# Claude Code, Antigravity (~/.gemini/config/mcp_config.json), Kimi (~/.kimi-code/mcp.json), generic JSON",
              json.dumps(snippets["json"], indent=2), "",
              "# Codex (~/.codex/config.toml) and Grok (~/.grok/config.toml)", snippets["codex_toml"].rstrip(), "",
              "# Claude Code CLI", snippets["claude_cli"].rstrip(), "",
              "# Hermes (config.yaml)", snippets["hermes_yaml"].rstrip(), ""]
    return "\n".join(lines)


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
                "toolsets", "live", "starts", "config", "acp", "parked")
        rows.append({
            "id": engine_id,
            "title": provider.get("title") or engine_id,
            "available": bool(provider.get("available")),
            "version": provider.get("version"),
            "path": provider.get("path"),
            "reason": provider.get("reason") or "",
            "import_check": engine_id in ("godot", "unreal") and bool(provider.get("available")),
            "mcp": {key: resolved[key] for key in keys if resolved.get(key) is not None},
        })
    return {
        "schema": 1,
        "engines": rows,
        "note": "Read-only: AssetForge detects engines and prints how to turn each MCP on; it never writes another "
                "tool's config or starts an editor server. Snippets: `assetforge engines --engine <id> --print-config`.",
    }
