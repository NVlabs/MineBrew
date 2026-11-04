"""Presets launch their installed agent, keep its config in the session, and configure it the way eval runs do."""

import json
import re
import shlex

import pytest

from polar.agent import AgentSpec, create_harness, presets
from polar.agent.models import MCPServerSpec

_MCP = [
    MCPServerSpec(name="files", transport="stdio", command="mcp-files", args=["--root", "/w"]),
    MCPServerSpec(name="web", transport="streamable-http", url="http://mcp.local/http"),
]
_INSTALLED = [cls for cls in map(presets.__dict__.get, presets.__all__) if cls.VERSION]


def _harness(name: str, model: str = "openai/policy", **settings):
    return create_harness(AgentSpec(harness=name, model_name=model, settings=settings))


def _configs(command: str) -> dict[str, str]:
    """The files a run step writes with ``write_config``, by path."""
    pattern = r"printf '%s' ((?:'[^']*'|\\')+) \| sed \"[^\"]*\" > (\S+)"
    return {path: shlex.split(quoted)[0] for quoted, path in re.findall(pattern, command)}


@pytest.mark.parametrize("cls", _INSTALLED, ids=lambda cls: cls.NAME)
def test_presets_start_the_installed_agent_and_leave_path_alone(cls) -> None:
    harness = _harness(cls.NAME)
    commands = " ".join(step.command for step in harness.run_steps("do it"))

    assert re.search(rf"(&&|\|) {re.escape(harness.prefix)}/(bin/|venv/bin/python )", commands)
    assert "PATH" not in commands and "nvm" not in commands
    assert all(path.startswith(f"/polar/session/{cls.NAME}/") for path in _configs(commands))


def test_pi_keeps_its_agent_dir_in_the_session_and_pins_compaction() -> None:
    step = _harness("pi", thinking="xhigh", context_window=73728).run_steps("go")[0]
    configs = _configs(step.command)

    models = json.loads(configs["/polar/session/pi/models.json"])
    [model] = models["providers"]["openai"]["models"]
    assert (model["id"], model["contextWindow"], model["thinkingLevelMap"]) == ("policy", 73728, {"xhigh": "xhigh"})
    assert models["providers"]["openai"]["baseUrl"] == "__POLAR_GATEWAY_BASE_URL__"
    assert json.loads(configs["/polar/session/pi/settings.json"]) == {
        "httpIdleTimeoutMs": 0,
        "compaction": {"reserveTokens": 16384, "keepRecentTokens": 20000},
        "cacheWarming": "off",
    }
    assert step.env["PI_CODING_AGENT_DIR"] == "/polar/session/pi"
    assert (step.env["PI_OFFLINE"], step.env["PI_SKIP_VERSION_CHECK"], step.env["PI_TELEMETRY"]) == ("1", "1", "0")
    assert "--thinking xhigh --print go </dev/null" in step.command


def test_pi_writes_its_mcp_servers_for_the_builtin_client() -> None:
    harness = create_harness(AgentSpec(harness="pi", model_name="openai/policy", mcp_servers=_MCP))
    mcp = json.loads(_configs(harness.run_steps("go")[0].command)["/polar/session/pi/mcp.json"])

    assert mcp["mcpServers"] == {
        "files": {"command": "mcp-files", "args": ["--root", "/w"]},
        "web": {"type": "streamable-http", "url": "http://mcp.local/http"},
    }


def test_openclaw_gets_its_window_no_web_tools_and_no_run_deadline() -> None:
    step = _harness("openclaw", context_window=131072).run_steps("go")[0]
    config = json.loads(_configs(step.command)["/polar/session/openclaw/openclaw.json"])

    provider = config["models"]["providers"]["openai"]
    assert provider["models"] == [
        {
            "id": "policy",
            "name": "policy",
            "input": ["text", "image"],
            "contextWindow": 131072,
            "maxTokens": 32768,
            "reasoning": True,
        }
    ]
    assert provider["timeoutSeconds"] == 3600
    assert config["tools"]["deny"] == ["message", "group:web"]
    assert config["memory"] == {"search": {"enabled": False}}
    assert config["agents"]["defaults"]["timeoutSeconds"] == 0
    assert step.env["OPENCLAW_CONFIG_PATH"] == "/polar/session/openclaw/openclaw.json"


def test_hermes_config_matches_eval_settings_without_the_browser() -> None:
    step = _harness("hermes", "Qwen3.5-9B").run_steps("go")[0]
    config = json.loads(_configs(step.command)["/polar/session/hermes/config.yaml"])

    assert config["compression"] == {"enabled": True, "threshold": 0.85}
    assert config["delegation"] == {"max_iterations": 50}
    assert config["skills"] == {"creation_nudge_interval": 0}
    assert config["agent"] == {"max_turns": 90}
    assert config["providers"]["polar"]["transport"] == "chat_completions"
    assert config["model"] == {
        "provider": "polar",
        "default": "Qwen3.5-9B",
        "context_length": 262144,
        "ollama_num_ctx": 0,
        "supports_vision": True,
    }
    assert "terminal" in config["toolsets"] and "browser" not in config["toolsets"]
    assert step.env["HERMES_LOCAL_STREAM_STALE_TIMEOUT"] == "3600"


def test_mini_swe_agent_waits_as_long_as_the_gateway() -> None:
    step = _harness("mini_swe_agent", "policy", step_limit=40).run_steps("go")[0]

    assert "-c mini -c model.model_kwargs.timeout=3600 -c agent.step_limit=40" in step.command
    assert step.env["MSWEA_GLOBAL_CONFIG_DIR"] == "/polar/session/mini_swe_agent"
    assert step.env["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"


def test_openhands_reads_its_instruction_from_a_file_and_passes_llm_settings() -> None:
    step = _harness("openhands_sdk", reasoning_effort="high", llm={"num_retries": 2}).run_steps("x" * 200_000)[0]

    assert "x" * 200_000 not in json.dumps(step.env)
    assert step.env["INSTRUCTION_FILE"] == "/polar/session/openhands_sdk/instruction.md"
    assert json.loads(step.env["LLM_CONFIG"]) == {
        "capability_overrides": {"supports_vision": True},
        "num_retries": 2,
        "reasoning_effort": "high",
    }
    assert "/opt/polar/openhands_sdk-1.59.0/venv/bin/python /opt/polar/openhands_sdk-1.59.0/run_agent.py" in step.command


def test_claude_code_reads_the_prompt_from_stdin_without_web_tools() -> None:
    step = _harness("claude_code", "policy", context_window=131072, max_output_tokens=16384).run_steps("- go")[0]

    assert step.command.startswith("mkdir -p /polar/session/claude_code && set -o pipefail && printf '%s' '- go' | ")
    assert "--permission-mode=bypassPermissions" in step.command
    assert "--disallowedTools=WebSearch,WebFetch --model=policy --print 2>&1" in step.command
    assert (step.env["CLAUDE_CONFIG_DIR"], step.env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"]) == (
        "/polar/session/claude_code", "131072"
    )
    assert step.env["CLAUDE_ENABLE_STREAM_WATCHDOG"] == "0" and step.env["DISABLE_AUTOUPDATER"] == "1"
    assert step.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "16384"
    assert step.env["ANTHROPIC_DEFAULT_FABLE_MODEL"] == step.env["CLAUDE_CODE_SUBAGENT_MODEL"] == "policy"
    assert step.env["FORCE_AUTO_BACKGROUND_TASKS"] == step.env["ENABLE_BACKGROUND_TASKS"] == "1"


def test_codex_talks_to_a_custom_responses_provider_with_root_keys_first() -> None:
    harness = create_harness(AgentSpec(harness="codex", model_name="openai/gpt-5.5", mcp_servers=_MCP))
    step = harness.run_steps("do it")[0]
    toml = _configs(step.command)["/polar/session/codex/config.toml"]

    # In TOML a key after a table header belongs to that table, so every root key comes first.
    root = toml.split("\n[")[0]
    assert 'model_provider = "polar"' in root and 'web_search = "disabled"' in root
    assert '[model_providers.polar]\nname = "polar"\nbase_url = "__POLAR_GATEWAY_BASE_URL__"' in toml
    assert 'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\nstream_idle_timeout_ms = 3600000' in toml
    assert '[mcp_servers."files"]\ncommand = "mcp-files"\nargs = ["--root", "/w"]' in toml
    assert '[mcp_servers."web"]\nurl = "http://mcp.local/http"' in toml
    assert "auth.json" not in step.command
    assert "--model gpt-5.5" in step.command and "-c model_reasoning_effort=high" in step.command
    assert step.env["CODEX_HOME"] == "/polar/session/codex"


def test_gemini_settings_pin_auth_drop_web_tools_and_compact_inside_our_window() -> None:
    harness = create_harness(
        AgentSpec(
            harness="gemini_cli",
            model_name="gemini-2.5-pro",
            settings={"reasoning_effort": "high", "context_window": 131072},
            mcp_servers=_MCP,
        )
    )
    step = harness.run_steps("go")[0]
    config = json.loads(_configs(step.command)["/polar/session/gemini_cli/.gemini/settings.json"])

    assert config["security"]["auth"]["selectedType"] == "gemini-api-key"
    assert config["experimental"] == {"skills": True}
    assert config["tools"]["exclude"] == ["google_web_search", "web_fetch"]
    assert config["model"]["compressionThreshold"] == 0.0625
    assert config["privacy"]["usageStatisticsEnabled"] is False and config["general"]["enableAutoUpdate"] is False
    assert config["mcpServers"]["files"] == {"command": "mcp-files", "args": ["--root", "/w"]}
    assert config["mcpServers"]["web"] == {"httpUrl": "http://mcp.local/http"}
    alias = "polar-gemini-2.5-pro-high"
    thinking = config["modelConfigs"]["customAliases"][alias]["modelConfig"]
    assert thinking["generateContentConfig"]["thinkingConfig"]["thinkingLevel"] == "HIGH"
    assert f"--model={alias}" in step.command
    assert step.env["GEMINI_CLI_HOME"] == "/polar/session/gemini_cli"


def test_qwen_pins_headless_openai_auth_and_turns_off_its_stream_watchdogs() -> None:
    step = _harness("qwen_code", "openai/qwen3-coder", context_window=131072).run_steps("go")[0]
    settings = json.loads(_configs(step.command)["/polar/session/qwen_code/settings.json"])

    assert "--auth-type openai" in step.command
    assert '--openai-base-url "$OPENAI_BASE_URL"' in step.command
    assert step.env["OPENAI_MODEL"] == "qwen3-coder"
    assert step.env["QWEN_HOME"] == "/polar/session/qwen_code"
    assert step.env["QWEN_STREAM_IDLE_TIMEOUT_MS"] == step.env["QWEN_STREAM_MAX_LIFETIME_MS"] == "0"
    assert settings["model"]["generationConfig"] == {
        "timeout": 3600000,
        "contextWindowSize": 131072,
        "modalities": {"image": True},
    }
    assert settings["telemetry"] == {"enabled": False}
    assert settings["memory"] == {"enableManagedAutoMemory": False, "enableManagedAutoDream": False}


def test_opencode_registers_a_chat_completions_provider_that_compacts() -> None:
    harness = create_harness(
        AgentSpec(
            harness="opencode",
            model_name="openai/policy",
            settings={"context_window": 131072, "reasoning_effort": "medium"},
            mcp_servers=_MCP,
        )
    )
    step = harness.run_steps("go")[0]
    config = json.loads(_configs(step.command)["/polar/session/opencode/config/opencode/opencode.json"])

    provider = config["provider"]["polar"]
    assert provider["npm"] == "@ai-sdk/openai-compatible"
    assert provider["options"] == {
        "baseURL": "{env:OPENAI_BASE_URL}",
        "apiKey": "{env:OPENAI_API_KEY}",
        "timeout": False,
        "chunkTimeout": False,
    }
    assert provider["models"]["policy"]["limit"] == {"context": 131072, "output": 32768}
    assert config["agent"] == {"title": {"disable": True}}
    assert config["permission"] == {"webfetch": "deny", "websearch": "deny"}
    assert config["mcp"]["files"] == {"type": "local", "command": ["mcp-files", "--root", "/w"]}
    assert config["mcp"]["web"] == {"type": "remote", "url": "http://mcp.local/http", "oauth": False}
    assert "--model=polar/policy run --format=json --variant=medium --dangerously-skip-permissions" in step.command
    assert step.env["XDG_CACHE_HOME"] == "/polar/session/opencode/cache"
    assert step.env["OPENCODE_DISABLE_MODELS_FETCH"] == step.env["OPENCODE_DISABLE_LSP_DOWNLOAD"] == "1"


@pytest.mark.parametrize("vision", [True, False])
def test_agents_that_ask_their_model_capabilities_hear_whether_the_policy_reads_images(vision: bool) -> None:
    def config(name: str, path: str) -> dict:
        command = _harness(name, vision=vision).run_steps("go")[0].command
        return json.loads(_configs(command)[f"/polar/session/{name}/{path}"])

    inputs = ["text", "image"] if vision else ["text"]
    assert config("pi", "models.json")["providers"]["openai"]["models"][0]["input"] == inputs
    assert config("openclaw", "openclaw.json")["models"]["providers"]["openai"]["models"][0]["input"] == inputs
    opencode = config("opencode", "config/opencode/opencode.json")["provider"]["polar"]["models"]["policy"]
    assert opencode["modalities"] == {"input": inputs, "output": ["text"]}
    assert config("qwen_code", "settings.json")["model"]["generationConfig"]["modalities"] == {"image": vision}
    assert config("hermes", "config.yaml")["model"]["supports_vision"] is vision
    llm = json.loads(_harness("openhands_sdk", vision=vision).run_steps("go")[0].env["LLM_CONFIG"])
    assert llm["capability_overrides"] == {"supports_vision": vision}
