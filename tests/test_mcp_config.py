"""Adding and removing MCP servers: what is refused, and the `claude mcp`
arguments built for what is not. Nothing here runs the CLI."""

import shutil
import subprocess

import mcp_config
import updater
from helpers import windows_only
from mcp_config import Spec


def spec(name="probe", kind="stdio", target="python server.py", extras="",
         scope="local"):
    return Spec(name, kind, target, extras, scope)


def test_a_name_follows_the_clis_rule():
    assert mcp_config.problem(spec(name="")).field == "name"
    assert mcp_config.problem(spec(name="my server")).field == "name"
    assert mcp_config.problem(spec(name="my_server-2")) is None


def test_a_web_address_has_to_be_one():
    assert mcp_config.problem(spec(kind="http", target="example.com")).field \
        == "target"
    assert mcp_config.problem(
        spec(kind="http", target="https://example.com/mcp?a=1&b=2")) is None


def test_a_bad_line_is_named_by_its_number():
    found = mcp_config.problem(spec(extras="KEY=1\n\nnot a pair"))
    assert found.field == "extras" and found.message.startswith("Line 3 ")
    found = mcp_config.problem(spec(kind="http", target="https://x.io",
                                    extras="Authorization Bearer x"))
    assert found.field == "extras"


@windows_only
def test_a_quoted_path_stays_one_argument():
    assert mcp_config.split_command(
        r'"C:\Program Files\node\node.exe" server.js --root "C:\My Notes"') \
        == [r"C:\Program Files\node\node.exe", "server.js", "--root",
            r"C:\My Notes"]


def test_options_come_before_the_name(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _p: None)
    args = mcp_config.add_args(spec(extras="A=1\nB=x&y %PATH%",
                                    scope="user"))
    assert args == ["mcp", "add", "-s", "user", "-t", "stdio",
                    "-e", "A=1", "-e", "B=x&y %PATH%", "--",
                    "probe", "python", "server.py"]
    args = mcp_config.add_args(spec(kind="http", target="https://x.io/mcp",
                                    extras="X-Key:  abc "))
    assert args == ["mcp", "add", "-s", "local", "-t", "http",
                    "-H", "X-Key: abc", "--", "probe", "https://x.io/mcp"]


@windows_only
def test_a_batch_file_is_run_through_cmd(monkeypatch):
    monkeypatch.setattr(shutil, "which",
                        lambda _p: r"C:\Program Files\nodejs\npx.CMD")
    args = mcp_config.add_args(spec(target="npx -y some-server"))
    assert args[-6:] == ["probe", "cmd", "/c", "npx", "-y", "some-server"]


def test_the_clis_error_is_said_without_its_terminal_escapes(monkeypatch):
    def run_cli(args, cwd=None, timeout=None):
        return subprocess.CompletedProcess(
            args, 1, "", 'No MCP server named "x" in\nuser scope\x1b[30G')
    monkeypatch.setattr(updater, "run_cli", run_cli)
    assert mcp_config.run(mcp_config.remove_args("x", "user"), ".") == (
        'No MCP server named "x" in user scope')


def test_success_is_no_error(monkeypatch):
    monkeypatch.setattr(updater, "run_cli", lambda args, cwd=None,
                        timeout=None: subprocess.CompletedProcess(args, 0))
    assert mcp_config.run(["mcp", "remove"], ".") is None


# ---- pasted JSON ------------------------------------------------------------

def test_claude_desktops_shape_gives_every_server(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _p: None)
    text = """{"mcpServers": {
        "files": {"command": "uvx", "args": ["files-mcp"]},
        "docs": {"url": "https://docs.example/mcp"}}}"""
    assert mcp_config.servers_from_json(text) == [
        ("files", {"command": "uvx", "args": ["files-mcp"]}),
        ("docs", {"url": "https://docs.example/mcp", "type": "http"}),
    ]


def test_vs_codes_shape_and_a_bare_name_map_are_read_too():
    for text in ('{"servers": {"docs": {"type": "sse", "url": "https://d/sse"}}}',
                 '{"mcp": {"servers": {"docs": {"type": "sse", "url": "https://d/sse"}}}}',
                 '{"docs": {"type": "sse", "url": "https://d/sse"}}'):
        assert mcp_config.servers_from_json(text) == [
            ("docs", {"type": "sse", "url": "https://d/sse"})]


def test_an_address_with_no_type_is_given_one():
    # The CLI refuses an address with no type: "Invalid configuration".
    found = mcp_config.servers_from_json(
        '{"a": {"url": "https://x/sse/"}, "b": {"serverUrl": "https://y/mcp"}}')
    assert found == [("a", {"url": "https://x/sse/", "type": "sse"}),
                     ("b", {"url": "https://y/mcp", "type": "http"})]


def test_one_servers_settings_need_a_name():
    text = '{"command": "node", "args": ["server.js"]}'
    assert mcp_config.servers_from_json(text).field == "name"
    assert mcp_config.servers_from_json(text, "mine") == [
        ("mine", {"command": "node", "args": ["server.js"]})]


def test_a_typed_name_renames_a_single_server_only():
    one = '{"mcpServers": {"docs": {"url": "https://d/mcp"}}}'
    assert mcp_config.servers_from_json(one, "help")[0][0] == "help"
    two = '{"a": {"url": "https://a/mcp"}, "b": {"url": "https://b/mcp"}}'
    assert [n for n, _c in mcp_config.servers_from_json(two, "help")] == ["a", "b"]


def test_a_name_the_cli_would_refuse_is_caught_where_it_can_be_fixed():
    spaced = '{"mcpServers": {"my docs": {"url": "https://d/mcp"}}}'
    problem = mcp_config.servers_from_json(spaced)
    assert problem.field == "name" and "my docs" in problem.message
    assert mcp_config.servers_from_json(spaced, "my-docs")[0][0] == "my-docs"
    assert mcp_config.servers_from_json(spaced, "bad name").field == "name"
    two = '{"my docs": {"url": "https://d/mcp"}, "b": {"url": "https://b/mcp"}}'
    assert mcp_config.servers_from_json(two).field == "json"


def test_json_with_no_server_or_no_json_at_all_says_so():
    for text in ("", "not json", "[1, 2]", '{"theme": "dark"}',
                 '{"mcpServers": {"x": {"args": []}}}'):
        assert mcp_config.servers_from_json(text).field == "json"


@windows_only
def test_a_pasted_batch_file_is_run_through_cmd(monkeypatch):
    monkeypatch.setattr(shutil, "which",
                        lambda p: r"C:\nodejs\npx.cmd" if p == "npx" else None)
    found = mcp_config.servers_from_json(
        '{"x": {"command": "npx", "args": ["-y", "pkg"]}}')
    assert found == [("x", {"command": "cmd", "args": ["/c", "npx", "-y", "pkg"]})]


def test_add_json_puts_options_before_the_name():
    args = mcp_config.add_json_args("x", {"url": "https://x/mcp",
                                          "type": "http"}, "user")
    assert args[:6] == ["mcp", "add-json", "-s", "user", "--", "x"]
    assert args[6] == '{"url": "https://x/mcp", "type": "http"}'
