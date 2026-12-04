"""Directory replay preserves Python import bindings and tracked history."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[4]


def run(root: Path, *argv: str) -> str:
    return subprocess.check_output(argv, cwd=root, text=True, stderr=subprocess.STDOUT)


def replay(root: Path, action: str) -> str:
    return run(root, sys.executable, str(ROOT / 'scripts/rename/core_layout.py'), action)


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_replay_resolves_cross_directory_imports_and_is_idempotent(tmp_path):
    run(tmp_path, 'git', 'init', '-q')
    consumer = 'src/mobe/daemon/impl/pac/run.py'
    history = 'docs/notes/history.md'
    write(tmp_path, consumer, 'from .. import cells, application\nfrom ..daemon_unused import thing\n')
    write(tmp_path, 'src/mobe/daemon/impl/cells/__init__.py', '')
    write(tmp_path, 'src/mobe/daemon/impl/application/__init__.py', '')
    write(tmp_path, 'src/mobe/daemon/impl/daemon_unused.py', 'thing = 1\n')
    write(tmp_path, 'run.sh', 'mobe.daemon.impl.pac.run src/mobe/daemon/impl/pac/run.py\n')
    write(tmp_path, history, 'mobe.daemon.impl.pac.run\n')
    run(tmp_path, 'git', 'add', '.')
    assert 'src/mobe/core/domain/pac/run.py' in replay(tmp_path, 'plan')
    assert (tmp_path / consumer).exists()
    replay(tmp_path, 'apply')
    migrated = (tmp_path / 'src/mobe/core/domain/pac/run.py').read_text()
    assert migrated == 'from .. import cells\nfrom ...app import application\nfrom ...app.daemon_unused import thing\n'
    assert (tmp_path / 'run.sh').read_text() == 'mobe.core.domain.pac.run src/mobe/core/domain/pac/run.py\n'
    assert (tmp_path / history).read_text() == 'mobe.daemon.impl.pac.run\n'
    assert '"moves": []' in replay(tmp_path, 'plan')
    assert '"rewrites": []' in replay(tmp_path, 'plan')


def test_replay_rejects_destination_collision_before_rewrites(tmp_path):
    run(tmp_path, 'git', 'init', '-q')
    old = 'src/mobe/daemon/impl/pac/run.py'
    new = 'src/mobe/core/domain/pac/run.py'
    write(tmp_path, old, 'import mobe.daemon.impl.pac\n')
    write(tmp_path, new, 'existing = True\n')
    run(tmp_path, 'git', 'add', '.')
    with pytest.raises(subprocess.CalledProcessError) as error:
        replay(tmp_path, 'apply')
    assert 'destination collisions' in error.value.output
    assert (tmp_path / old).read_text() == 'import mobe.daemon.impl.pac\n'
    assert (tmp_path / new).read_text() == 'existing = True\n'
