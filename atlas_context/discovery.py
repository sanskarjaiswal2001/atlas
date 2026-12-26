"""Project explicitly supplied JSON MCP configuration to Atlas facts."""
import json

from .graph import name

MAX_CONFIG_BYTES = 1024 * 1024


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError('non-JSON constant')


def read_config(stream):
    """Read one bounded UTF-8 JSON document without exposing parse details."""
    raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        raise ValueError('MCP config exceeds 1 MiB')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise ValueError('MCP config must be valid UTF-8 JSON with unique keys') from None


def discover(harness, config):
    """Return names-only facts; an MCP alias is local to its harness."""
    agent = f'agent:{name(harness)}'
    servers = config.get('mcpServers') if isinstance(config, dict) else None
    if not isinstance(servers, dict):
        raise ValueError('expected an mcpServers object')

    aliases = []
    for alias, entry in servers.items():
        if not isinstance(entry, dict):
            raise ValueError('expected an object for each MCP server entry')
        disabled = entry.get('disabled', False)
        if not isinstance(disabled, bool):
            raise ValueError('expected a boolean disabled flag')
        name(alias)
        if not disabled:
            aliases.append(alias)
    return {'facts': [[agent, 'depends_on', f'mcp:{harness}/{alias}'] for alias in sorted(aliases)]}
