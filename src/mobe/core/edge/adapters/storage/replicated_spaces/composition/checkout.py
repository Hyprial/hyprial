# Decision record (phase D, package D4b, 2026-11-25): a checkout first looks
# the space up through the facade; a space the startup scan refused raises
# ``ORGFS_LAYOUT_UNSUPPORTED`` with its data unchanged and no checkout
# directory is created (design §2.7).  Every other lookup failure keeps the
# existing path, so an unknown space still answers ``checkout-io`` from the
# checkout authority (reported as a design issue in the D4b report).
from __future__ import annotations


import json




from mobe.kernel import ipc_errors

from mobe.core.edge.adapters.storage.replicated_spaces.api  import OrgFsError


from mobe.core.edge.adapters.storage.replicated_spaces.projection.checkout_authority  import CheckoutAuthority


from mobe.core.edge.adapters.storage.replicated_spaces.composition.vocabulary import _CheckoutSpace

class RuntimeCheckout:
    """Responsibility methods on the sole OrgFsRuntime state host.

    This class never constructs, copies, or persists an independent host.
    """


    def _write_checkout_config(self) -> None:
        with self._checkout_config_lock:
            with self._checkout_lock:
                spaces = sorted(self._checkouts)
            self._checkout_config.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._checkout_config.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(
                    {"schemaVersion": 1, "spaces": spaces},
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            temporary.replace(self._checkout_config)


    def _restore_checkouts(self) -> None:
        try:
            value = json.loads(self._checkout_config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as exc:
            if self.logger is not None:
                self.logger("warn", "orgfs.checkout.restore-failed", detail=str(exc))
            return
        spaces = value.get("spaces") if isinstance(value, dict) else None
        if not isinstance(spaces, list):
            return
        for space_id in spaces:
            if not isinstance(space_id, str) or space_id not in self.stores:
                continue
            try:
                self._set_checkout(space_id, True, persist=False)
            except Exception as exc:
                if self.logger is not None:
                    self.logger(
                        "warn",
                        "orgfs.checkout.restore-failed",
                        spaceId=space_id,
                        detail=str(exc),
                    )


    def _set_checkout(
        self, space_id: str, enabled: bool, *, persist: bool
    ) -> dict[str, object]:
        root = self.state_dir / "orgfs" / "spaces" / space_id / "checkout"
        with self._checkout_lock:
            if self._checkout_closing:
                raise OrgFsError("unavailable", {"message": "checkouts are closing"})
            authority = self._checkouts.get(space_id)
            if authority is None:
                authority = CheckoutAuthority(
                    self.facade, self.blobs, space_id, root,
                    actor_host=self._actor_hosts.host,
                )
                if enabled:
                    self._checkouts[space_id] = authority
        if enabled:
            try:
                authority.enable()
            except Exception:
                with self._checkout_lock:
                    if self._checkouts.get(space_id) is authority:
                        self._checkouts.pop(space_id, None)
                authority.close(timeout=5.0)
                raise
        else:
            try:
                authority.disable()
            finally:
                with self._checkout_lock:
                    if self._checkouts.get(space_id) is authority:
                        self._checkouts.pop(space_id, None)
                authority.close(timeout=5.0)
        if persist:
            self._write_checkout_config()
        return {"spaceId": space_id, "enabled": enabled, "path": str(root)}


    def checkout(self, space_id: str, enabled: bool) -> dict[str, object]:
        return self._ask_lifecycle(_CheckoutSpace(space_id, bool(enabled)))  # type: ignore[return-value]


    def _checkout_sync(self, space_id: str, enabled: bool) -> dict[str, object]:
        try:
            self.facade.space_meta(space_id)
        except OrgFsError as exc:
            if exc.code == ipc_errors.ORGFS_LAYOUT_UNSUPPORTED:
                raise
        return self._set_checkout(space_id, bool(enabled), persist=True)
