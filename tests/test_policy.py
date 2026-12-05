"""Tool selection must hide and reject disabled calls before any workspace I/O."""
import asyncio
import json
import os
import subprocess
import sys
import pytest
from kasm_use import policy, server, tools


@pytest.fixture(autouse=True)
def reset_policy(monkeypatch):
    monkeypatch.setattr(policy, '_enabled', None)
    monkeypatch.delenv('KASM_ENABLED_TOOLS', raising=False)


def test_catalog_matches_policy():
    assert policy.ALL == {n for n, *_ in tools._TOOLS}


def test_groups_and_individual_tools():
    selected = policy.configure('inventory,sessions,view,clipboard-read,kasm_upload')
    assert 'kasm_clipboard_get' in selected
    assert 'kasm_clipboard_set' not in selected
    assert 'kasm_download' not in selected
    assert 'kasm_click' not in selected


@pytest.mark.parametrize('spec', ['', 'typo', 'all,none', 'inventory,', 'kasm_start'])
def test_invalid_policy_fails_closed(spec):
    with pytest.raises(ValueError):
        policy.configure(spec)


def test_policy_fixed_until_restart_configuration(monkeypatch):
    monkeypatch.setenv('KASM_ENABLED_TOOLS', 'inventory')
    assert policy.current() == frozenset(policy.GROUPS['inventory'])
    monkeypatch.setenv('KASM_ENABLED_TOOLS', 'all')
    assert policy.current() == frozenset(policy.GROUPS['inventory'])


def test_disabled_tools_hidden_and_cannot_be_called(monkeypatch):
    policy.configure('inventory')
    monkeypatch.setitem(server.HANDLERS, 'kasm_upload', lambda args: pytest.fail('must not dispatch'))
    assert {t.name for t in asyncio.run(server.list_tools())} == set(policy.GROUPS['inventory'])
    with pytest.raises(PermissionError, match='disabled'):
        asyncio.run(server.call_tool('kasm_upload', {'local_file': 'secret.txt'}))
    policy.configure('none')
    assert asyncio.run(server.list_tools()) == []


def test_prompt_reports_effective_selection():
    policy.configure('inventory')
    result = asyncio.run(server.get_prompt('kasm-workflow', {'mode': 'clipboard'}))
    assert 'Enabled tools: kasm_capabilities, kasm_list' in result.messages[0].content.text
    with pytest.raises(ValueError):
        asyncio.run(server.get_prompt('kasm-workflow', {'mode': 'wrong'}))


def test_hermes_registers_only_enabled_tools():
    policy.configure('inventory')
    registered = []
    class Context:
        def register_tool(self, **kwargs):
            registered.append(kwargs)
    tools.register(Context())
    assert {t['name'] for t in registered} == set(policy.GROUPS['inventory'])
    policy.configure('none')
    with pytest.raises(PermissionError):
        registered[0]['handler']({})


def test_cli_list_needs_no_credentials():
    env = {k: v for k, v in os.environ.items() if not k.startswith('KASM_')}
    result = subprocess.run([sys.executable, '-m', 'kasm_use.server', '--enabled-tools', 'inventory', '--list-tools'],
                            env=env, text=True, capture_output=True, check=True, timeout=15)
    assert set(json.loads(result.stdout)['enabled']) == set(policy.GROUPS['inventory'])


def test_stdio_protocol_policy_and_prompt():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    async def check():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'kasm_use.server'], env={
            **os.environ, 'KASM_API_URL': 'https://invalid.example', 'KASM_API_KEY': 'dummy',
            'KASM_API_KEY_SECRET': 'dummy', 'KASM_USER_ID': 'dummy', 'KASM_ENABLED_TOOLS': 'inventory'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                assert {t.name for t in (await client.list_tools()).tools} == set(policy.GROUPS['inventory'])
                result = await client.call_tool('kasm_upload', {'local_file': 'dummy.txt'})
                assert result.isError and 'disabled' in result.content[0].text
                assert (await client.list_prompts()).prompts[0].name == 'kasm-workflow'
                assert 'Enabled tools: kasm_capabilities, kasm_list' in (await client.get_prompt('kasm-workflow', {'mode': 'files'})).messages[0].content.text
    asyncio.run(check())
