"""Pure-state model admission must join durable reads with serialized publication."""

from dataclasses import replace
from types import SimpleNamespace
import unittest

from hyprial.daemon.impl.application.model_binding import admission
from hyprial.daemon.impl.application.model_binding.admission import (
    ModelLaunchAdmissionError,
)
from hyprial.daemon.impl.desired_state.bindings.models import Cleanup
from hyprial.daemon.impl.desired_state.bindings.store import ModelBindingStore
from hyprial.daemon.impl.desired_state.documents import DesiredState
from hyprial.daemon.impl.state_persistence.model_bindings import ModelBindingPort
from hyprial.daemon.impl.state_persistence.ports import _Generation, _Projection


class _MemoryBindingStore:
    def __init__(self, owner):
        self._owner = owner

    def status(self, agent_id, member_id):
        return ModelBindingStore(self._owner).status(agent_id, member_id)

    def mark_cleanup(
        self, agent_id, entity_token, destroy_attempt, *, expected_attempt=None
    ):
        marker = Cleanup(agent_id, entity_token, destroy_attempt)
        self._owner.state = replace(
            self._owner.state, model_agent_lifecycle=(marker,)
        )
        return marker

    def rollback_cleanup(self, agent_id, entity_token, destroy_attempt):
        self._owner.state = replace(self._owner.state, model_agent_lifecycle=())


class _MemoryDesiredStore:
    def __init__(self, state):
        self.state = state
        self.read_error = None
        self.model_binding_store = _MemoryBindingStore(self)

    def load(self):
        if self.read_error is not None:
            raise self.read_error
        return self.state

    def published_state(self):
        return self.load()


class _MemoryProjection:
    def __init__(self, state):
        self._projection = _Projection(state)
        self.failed = False
        self.publish_calls = 0

    def publish(self, desired):
        self.publish_calls += 1
        if self.failed:
            raise RuntimeError("projection unavailable")
        self._projection.publish(desired)

    def read(self):
        return self._projection.read()

    @property
    def version(self):
        return self._projection.read().version


class _MemoryOwner:
    def __init__(self, store, projection):
        self._desired_store = store
        self._projection = projection
        self.completions = []
        self.generation = _Generation(
            1,
            store,
            None,
            projection,
            self._complete,
            SimpleNamespace(enabled=False),
        )

    def _complete(self, correlation_id, generation, result, error):
        self.completions.append((correlation_id, generation, result, error))

    def projection(self):
        return self._projection.read()

    def call_settled(self, command):
        self.generation(command)
        _, _, result, error = self.completions[-1]
        if error is not None:
            raise error
        return result


class _MemoryDesiredPort:
    def __init__(self, owner):
        self._owner = owner
        self.model_binding_store = ModelBindingPort(self)

    def load(self):
        return self._owner.projection().desired


class _World:
    def __init__(self, *, marked=False):
        marker = Cleanup("agent", "entity", "destroy") if marked else None
        state = DesiredState(
            schema_version=4,
            model_agent_lifecycle=() if marker is None else (marker,),
        )
        self.store = _MemoryDesiredStore(state)
        self.projection = _MemoryProjection(state)
        self.owner = _MemoryOwner(self.store, self.projection)
        self.desired = _MemoryDesiredPort(self.owner)
        self.port = self.desired.model_binding_store
        self.app = SimpleNamespace(desired_state=self.desired)
        self.agent = SimpleNamespace(agent_id="agent")

    def status(self):
        return admission.status(self.app, self.agent, "member")

    def durable_markers(self):
        return self.store.state.model_agent_lifecycle

    def projected_markers(self):
        return self.owner.projection().desired.model_agent_lifecycle


class ModelBindingProjectionAdmissionTests(unittest.TestCase):
    def assert_refused(self, world, reason):
        with self.assertRaises(ModelLaunchAdmissionError) as caught:
            world.status()
        self.assertEqual(caught.exception.data["reason"], reason)

    def commit_marker_without_publication(self, world):
        world.projection.failed = True
        with self.assertRaisesRegex(RuntimeError, "projection unavailable"):
            world.port.mark_cleanup("agent", "entity", "destroy")
        self.assertEqual(len(world.durable_markers()), 1)
        self.assertEqual(world.projected_markers(), ())

    def test_marked_commit_with_failed_publication_is_unconfirmable(self):
        world = _World()
        self.commit_marker_without_publication(world)
        self.assert_refused(world, "state-unreadable")

    def test_marked_commit_after_publication_recovery_remains_refused(self):
        world = _World()
        self.commit_marker_without_publication(world)
        world.projection.failed = False
        self.assert_refused(world, "destroy-cleanup-pending")

    def test_unmarked_without_any_fault_remains_admitted(self):
        world = _World()
        result = world.status()
        self.assertIsNone(result.cleanup)
        self.assertIsNone(result.pending)
        version = world.projection.version
        world.projection.publish(world.store.state)
        self.assertEqual(world.projection.version, version)

    def test_unmarked_commit_after_publication_recovery_is_admitted(self):
        world = _World(marked=True)
        world.projection.failed = True
        with self.assertRaisesRegex(RuntimeError, "projection unavailable"):
            world.port.rollback_cleanup("agent", "entity", "destroy")
        self.assertEqual(world.durable_markers(), ())
        self.assertEqual(len(world.projected_markers()), 1)
        world.projection.failed = False
        result = world.status()
        self.assertIsNone(result.cleanup)
        self.assertIsNone(result.pending)
        self.assertEqual(world.projected_markers(), ())

    def test_only_durable_read_failure_is_unconfirmable(self):
        world = _World()
        world.store.read_error = RuntimeError("durable read unavailable")
        self.assert_refused(world, "state-unreadable")
        self.assertEqual(world.projection.publish_calls, 0)

    def test_unmarked_read_with_failed_publication_is_unconfirmable(self):
        world = _World()
        world.projection.failed = True
        self.assert_refused(world, "state-unreadable")


if __name__ == "__main__":
    unittest.main()
