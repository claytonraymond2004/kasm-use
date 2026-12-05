#!/usr/bin/env python3
"""Copy portable skills into a chosen client's skill directory; never overwrite."""
import argparse
from pathlib import Path
import shutil

NAMES = ('kasm-workspaces', 'kasm-server-admin')


def install(target, source=None):
    source = source or Path(__file__).resolve().parents[1] / 'skills'
    target = Path(target).expanduser().resolve()
    for name in NAMES:
        if (target / name).exists() or (target / name).is_symlink():
            raise FileExistsError(f'{target / name} already exists; review it before updating.')
        if not (source / name / 'SKILL.md').is_file():
            raise FileNotFoundError(f'Missing skill: {name}')
    target.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        shutil.copytree(source / name, target / name)
        print(target / name / 'SKILL.md')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True, help='Skill directory supported by your client')
    args = parser.parse_args()
    install(args.target)
