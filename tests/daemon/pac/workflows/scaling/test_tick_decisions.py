"""Scheduling changes retain the released tick's durable decisions.

Decision (2026-12-03, product rename): ``scenarioSha256`` was recorded again.
The product rename changed four import lines of the scenario module and
nothing else in it, so its bytes and their digest moved; the decision
transcript in the reference did not change and is still compared in full.
``baselineHead`` is a historical commit and stays.
"""

import hashlib
import json
from pathlib import Path

from . import scenario


def test_tick_decisions_match_the_released_reference(tmp_path):
    reference = json.loads(Path(__file__).with_name('baseline_decisions.json').read_text())
    assert reference['baselineHead'] == '90d5c535b719567661ab74125ff7648fba1d0440'
    assert hashlib.sha256(Path(scenario.__file__).read_bytes()).hexdigest() == reference['scenarioSha256']
    assert scenario.transcript(tmp_path / 'candidate') == reference['decisions']
