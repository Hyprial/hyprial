"""Canonical test package; no runtime product exports."""

from functools import partial
from types import MappingProxyType

from mobe.core.domain.pac.contracts.workflow import load_workflow_text
from mobe.core.domain.pac.routine.contracts.schema import load_routine_text
from mobe.kernel import TIERS

TIER_LAUNCHES = MappingProxyType({tier: pool[0] for tier, pool in TIERS.items()})
load_authored_workflow = partial(load_workflow_text, tier_launches=TIER_LAUNCHES)
load_authored_routine = partial(load_routine_text, tier_launches=TIER_LAUNCHES)
