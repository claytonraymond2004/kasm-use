import runpy
from pathlib import Path
import pytest


def test_installer_copies_complete_skills_without_overwriting(tmp_path):
    root = Path(__file__).resolve().parents[1]
    installer = runpy.run_path(str(root / 'scripts/install_skills.py'))
    installer['install'](tmp_path)
    for name in installer['NAMES']:
        assert (tmp_path / name / 'SKILL.md').read_text() == (root / 'skills' / name / 'SKILL.md').read_text()
        assert (tmp_path / name / 'agents/openai.yaml').is_file()
    customized = tmp_path / 'kasm-workspaces/SKILL.md'
    customized.write_text('local customization')
    with pytest.raises(FileExistsError):
        installer['install'](tmp_path)
    assert customized.read_text() == 'local customization'
