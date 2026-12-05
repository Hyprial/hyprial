"""Exact logical selections and revision-fenced launch preparation."""

from hashlib import sha256

from mobe.error import codes
from mobe.core.runtime.agent.desired_state.bindings.models import (
    LogicalConfiguration,
    canonical,
    record,
    text,
)
from mobe.core.runtime.ports import ModelProviderError, ModelProviderPort

from .coordinator import cell_fence, refuse


def intent_digest(member, harness, model):
    return sha256(
        canonical({"member": member, "harness": harness, "model": model}).encode()
    ).hexdigest()


def logical_configuration(member, selection):
    raw = record(selection, ("model", "harness", "mode"))
    model, harness = text(raw["model"]), text(raw["harness"])
    return LogicalConfiguration.from_json(
        {
            **raw,
            "schemaVersion": 2,
            "intentDigest": intent_digest(text(member), harness, model),
        }
    )


class GatewayModels:
    def __init__(self, provider: ModelProviderPort, supports):
        self.provider = provider
        self.supports = supports

    def check_mode(self, config):
        if not self.supports(config.harness, config.mode):
            refuse(codes.MODEL_COMBINATION_UNSUPPORTED, "mode", "admission")

    def authorize(self, config):
        self.check_mode(config)
        try:
            available = self.provider.list_models()
        except ModelProviderError:
            refuse(codes.SERVICE_UNAVAILABLE, "gateway-unavailable", "validate")
        if config.model not in available:
            refuse(codes.TARGET_NOT_FOUND, "model-not-found", "validate")

    def prepare_launch(
        self, coordinator, binding_ref, binding_revision, *, resume_model=None
    ):
        def confirmed_binding():
            state = coordinator.active_status()
            if state.pending is not None:
                refuse(codes.MODEL_CONFIGURATION_INCOMPLETE, "operation-in-progress")
            binding = state.binding
            if (
                binding is None
                or binding.binding_ref != binding_ref
                or binding.binding_revision != binding_revision
            ):
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "revision-mismatch")
            config = binding.configuration
            if not isinstance(config, LogicalConfiguration):
                refuse(codes.MODEL_CONFIGURATION_INVALID, "binding-format")
            _, intent = coordinator.cell.read()
            if intent != {
                "kind": config.harness,
                "model": config.model,
            } or config.intent_digest != intent_digest(
                coordinator.member,
                config.harness,
                config.model,
            ):
                refuse(codes.MODEL_CONFIGURATION_CONFLICT, "cell-intent-mismatch")
            return config

        with cell_fence(coordinator.scope, coordinator.cell.cell_id):
            config = confirmed_binding()
        self.check_mode(config)
        if resume_model is not None and resume_model != config.model:
            refuse(codes.MODEL_RESUME_MISMATCH, "model-mismatch", "admission")
        try:
            execution = self.provider.prepare_model(config.model)
        except ModelProviderError as error:
            if error.reason == "model_not_found":
                refuse(codes.TARGET_NOT_FOUND, "model-not-found", "admission")
            refuse(codes.SERVICE_UNAVAILABLE, "gateway-unavailable", "admission")
        if execution.model_id != config.model:
            refuse(codes.MODEL_CONFIGURATION_CONFLICT, "model-mismatch", "admission")
        with cell_fence(coordinator.scope, coordinator.cell.cell_id):
            confirmed_binding()
        return execution
