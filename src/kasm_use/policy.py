"""Operator-owned tool selection, fixed for a running server process."""
import os

GROUPS = {
    'inventory': ('kasm_list', 'kasm_capabilities'),
    'sessions': ('kasm_start', 'kasm_stop'),
    'view': ('kasm_look',),
    'input': ('kasm_click', 'kasm_drag', 'kasm_type', 'kasm_key', 'kasm_scroll'),
    'clipboard-read': ('kasm_clipboard_get',),
    'clipboard-write': ('kasm_clipboard_set',),
    'upload': ('kasm_upload',),
    'download': ('kasm_downloads', 'kasm_download'),
}
GROUPS['desktop'] = GROUPS['view'] + GROUPS['input']
GROUPS['clipboard'] = GROUPS['clipboard-read'] + GROUPS['clipboard-write']
GROUPS['files'] = GROUPS['upload'] + GROUPS['download']
ALL = frozenset(name for names in GROUPS.values() for name in names)
_enabled = None


def expand(spec: str) -> frozenset[str]:
    """Expand names/groups. Empty/unknown values fail closed; 'none' is explicit."""
    values = [part.strip() for part in spec.split(',')]
    if values == ['none']:
        return frozenset()
    if not all(values) or 'none' in values:
        raise ValueError("Use comma-separated tool/group names, 'all', or 'none' alone.")
    selected = set()
    for value in values:
        if value == 'all':
            selected.update(ALL)
        elif value in GROUPS:
            selected.update(GROUPS[value])
        elif value in ALL:
            selected.add(value)
        else:
            raise ValueError(f'Unknown Kasm tool or group: {value}')
    return frozenset(selected)


def validate(selected):
    if 'kasm_start' in selected and 'kasm_stop' not in selected:
        raise ValueError('kasm_start requires kasm_stop so new sessions can be cleaned up.')
    return selected


def configure(spec=None):
    global _enabled
    selected = validate(expand(os.environ.get('KASM_ENABLED_TOOLS', 'all') if spec is None else spec))
    _enabled = selected
    return selected


def current():
    if _enabled is None:
        configure()
    return _enabled


def require(name):
    if name not in current():
        raise PermissionError(f'Tool {name} is disabled by the server operator. Do not bypass it.')
