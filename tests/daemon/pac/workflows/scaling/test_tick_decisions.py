"""Scheduling changes retain the released tick's durable decisions.

Decision (2026-12-03, product rename): ``scenarioSha256`` was recorded again.
The product rename changed four import lines of the scenario module and
nothing else in it, so its bytes and their digest moved; the decision
transcript in the reference did not change and is still compared in full.
``baselineHead`` is a historical commit and stays.

Decision (#163, core layout): verify the existing scenario digest by reversing
only the four exact import line moves. Run the current scenario against the
full decision transcript from the same released reference.

Decision (D8): reverse the two exact loader-injection lines for the historical
source check. The current composed loader still runs for the transcript check.
"""

import hashlib
import json
from pathlib import Path

from . import scenario


def test_tick_decisions_match_the_released_reference(tmp_path):
    reference = json.loads(Path(__file__).with_name('baseline_decisions.json').read_text())
    assert reference['baselineHead'] == '90d5c535b719567661ab74125ff7648fba1d0440'
    source = Path(scenario.__file__).read_bytes()
    for current, previous, symbol in (
        ('mobe.core.domain.messaging.inbox.links.io', 'mobe.daemon.impl.inbox.links.io', 'InboxIoDeferred'),
        ('mobe.core.domain.pac.graphs.reactor', 'mobe.daemon.impl.pac.graphs.reactor', 'PacReactor'),
        ('mobe.core.domain.pac.storage.store', 'mobe.daemon.impl.pac.storage.store', 'PacGraphStore'),
        ('mobe.core.domain.pac.workflows.runtime', 'mobe.daemon.impl.pac.workflows.runtime', 'GraphWorkflowService'),
    ):
        migrated = f'from {current} import {symbol}\n'.encode('ascii')
        assert source.count(migrated) == 1, migrated
        source = source.replace(migrated, f'from {previous} import {symbol}\n'.encode('ascii'), 1)
    for injection in (
        b'from tests.support.pac import load_authored_workflow\n',
        b'        load_authored=load_authored_workflow,\n',
    ):
        assert source.count(injection) == 1, injection
        source = source.replace(injection, b'', 1)
    assert hashlib.sha256(source).hexdigest() == reference['scenarioSha256']
    assert scenario.transcript(tmp_path / 'candidate') == reference['decisions']
