"""Assemble the binding coordinator with this daemon's Cell and storage ports."""

from mobe.core.runtime.agent.interface import Coordinator as RuntimeCoordinator

from .cell import CellIntent


def Coordinator(app, agent, member, *, authorize):
    return RuntimeCoordinator(
        app, agent.agent_id, member, store=app.desired_state.model_binding_store,
        cell=CellIntent(app, agent, member), authorize=authorize,
    )
