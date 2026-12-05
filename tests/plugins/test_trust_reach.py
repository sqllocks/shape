"""W1-18: the statement of plugin reach in docs/plugins/trust-model.md matches the plugin source.

Every first-party plugin has a row, and every environment variable name and fixed host that a
plugin's code names appears in the document: a plugin that starts reading a new variable or
contacting a new host fails this test until the statement is updated.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs" / "plugins" / "trust-model.md").read_text(encoding="utf-8")
PLUGINS = sorted(p.name for p in (ROOT / "plugins").iterdir() if (p / "src").is_dir())
ENV_LITERAL = re.compile(r"""["']((?:SHAPE|PG|MYSQL)_[A-Z_]*[A-Z]|PGPASSWORD|MYSQL_PWD)["']""")
HOST = re.compile(r"""https?://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)""")
# Hosts that only appear as text, for example in an error message or a generated file's schema URL.
TEXT_ONLY_HOSTS = {"developer.microsoft.com", "example.test", "kql.example.test"}


def sources(plugin: str):
    for path in (ROOT / "plugins" / plugin / "src").rglob("*.py"):
        if path.name in {"testing.py", "scenarios.py"}:
            continue
        yield path, path.read_text(encoding="utf-8")


def test_every_plugin_has_a_row():
    assert PLUGINS == [
        "shape-behavior",
        "shape-claims",
        "shape-databases",
        "shape-dbt",
        "shape-domains",
        "shape-eventhubs",
        "shape-fabric",
        "shape-healthcare-codes",
        "shape-healthcare-standards",
        "shape-integrations",
        "shape-kafka",
        "shape-simulation",
        "shape-sqlserver",
    ]
    for plugin in PLUGINS:
        assert f"| `{plugin}` |" in DOC, plugin


@pytest.mark.parametrize("plugin", PLUGINS)
def test_environment_variables_are_listed(plugin):
    row = next(line for line in DOC.splitlines() if line.startswith(f"| `{plugin}` |"))
    names = {m for _, text in sources(plugin) for m in ENV_LITERAL.findall(text)} - {"SHAPE_API"}
    names |= {
        m
        for _, text in sources(plugin)
        for m in re.findall(r"password_env\s*=\s*\(([^)]*)\)", text)
        for m in re.findall(r"[A-Z_]{4,}", m)
    }
    missing = sorted(n for n in names if n not in row)
    assert not missing, (
        f"{plugin}: environment variables not in its row of trust-model.md: {missing}"
    )


@pytest.mark.parametrize("plugin", PLUGINS)
def test_fixed_hosts_are_listed(plugin):
    row = next(line for line in DOC.splitlines() if line.startswith(f"| `{plugin}` |"))
    hosts = set()
    for _, text in sources(plugin):
        for line in text.splitlines():
            if line.lstrip().startswith(("#", '"""')) or "VAULT" in line:
                continue
            hosts |= set(HOST.findall(line))
    hosts -= TEXT_ONLY_HOSTS
    hosts = {h for h in hosts if "." in h and not h.startswith("host")}
    missing = sorted(h for h in hosts if h.replace("api.", "api.") not in row and h not in row)
    assert not missing, f"{plugin}: hosts not in its row of trust-model.md: {missing}"


# The documented process calls are the Fabric kinit sign-in and the opt-in claims Codex CLI.
# All other plugin files must pass the original process and socket checks.
SUBPROCESS_FILES = {("shape-fabric", "kerberos.py")}
CODEX_PARAPHRASE = "plugins/shape-claims/src/shape_claims/paraphrase.py"


def test_no_plugin_starts_a_subprocess_or_opens_a_socket():
    """Reject process and socket calls outside the documented paths."""
    bad = re.compile(r"\b(subprocess|os\.system|os\.popen|socket\.socket|import socket)\b")
    hits = []
    for plugin in PLUGINS:
        for path, text in sources(plugin):
            found = bad.findall(text)
            if (plugin, path.name) in SUBPROCESS_FILES or path.relative_to(
                ROOT
            ).as_posix() == CODEX_PARAPHRASE:
                found = [m for m in found if m != "subprocess"]
            hits += [f"{path.name}: {m}" for m in found]
    assert not hits, hits


def test_the_subprocess_the_statement_names_is_kinit_with_an_argument_list():
    for plugin, name in SUBPROCESS_FILES:
        text = (ROOT / "plugins" / plugin / "src" / "shape_fabric" / name).read_text("utf-8")
        assert "subprocess.run(" in text and "[kinit," in text and "shell=True" not in text
        assert "os.system" not in text and "os.popen" not in text
    assert "runs the system's `kinit`" in DOC


def test_only_the_documented_codex_commands_can_start():
    tree = ast.parse((ROOT / CODEX_PARAPHRASE).read_text(encoding="utf-8"))
    nodes = list(ast.walk(tree))
    assert not any(
        isinstance(node, ast.ImportFrom) and node.module == "subprocess" for node in nodes
    )
    assert all(
        alias.asname is None
        for node in nodes
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "subprocess"
    )
    attributes = [
        node
        for node in nodes
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "subprocess"
    ]
    assert sorted(node.attr for node in attributes) == ["TimeoutExpired", "run", "run"]
    assert sum(isinstance(node, ast.Name) and node.id == "subprocess" for node in nodes) == len(
        attributes
    )
    calls = sorted(
        (
            node
            for node in nodes
            if isinstance(node, ast.Call) and any(node.func is attr for attr in attributes)
        ),
        key=lambda node: node.lineno,
    )
    login, execution = calls
    assert all(len(call.args) == 1 for call in calls)
    assert ast.literal_eval(login.args[0]) == ["codex", "login", "status"]
    assert isinstance(execution.args[0], ast.List)
    assert [ast.unparse(arg) for arg in execution.args[0].elts] == [
        repr("codex"),
        repr("--ask-for-approval"),
        repr("never"),
        repr("exec"),
        repr("--sandbox"),
        repr("read-only"),
        repr("--ignore-user-config"),
        repr("--ephemeral"),
        repr("--skip-git-repo-check"),
        repr("--model"),
        "self.model_id",
        repr("--output-last-message"),
        "str(reply)",
        repr("-"),
    ]
    assert {keyword.arg for keyword in login.keywords} == {
        "capture_output",
        "text",
        "timeout",
        "check",
    }
    assert {keyword.arg for keyword in execution.keywords} == {
        "cwd",
        "input",
        "capture_output",
        "text",
        "encoding",
        "timeout",
        "check",
    }
    assert "`codex login status`" in DOC and "`codex exec`" in DOC


def test_statement_says_what_the_checks_do_not_do():
    low = DOC.lower()
    assert "what loaded code does" in low
    assert "can reach everything" in low
    assert "no sandbox" in low
