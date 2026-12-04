"""Durable, confirmed OrgFS → Zenoh marker → tailnet revoke orchestration."""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from mobe.kernel import ipc_errors, lock_exclusive, unlock
from .settings import durable_json_write as atomic_json_write
from ..policy import ForwardingSidecarError


def _identity_digest(row):
    values = [row.get(key) for key in ('owner', 'masterPublic', 'serverPublic')]
    if not all(isinstance(value, str) and value for value in values):
        return None
    return hashlib.sha256(json.dumps(values, separators=(',', ':')).encode()).hexdigest()


def _key_digests(row):
    return {hashlib.sha256(value.encode()).hexdigest()
            for key in ('masterPublic', 'serverPublic')
            if isinstance(value := row.get(key), str) and value}


class RemovalJournal:
    def __init__(self, home: Path, rpc, *, local_device: str, operator: str | None = None):
        self.root = Path(home) / 'tailnet' / 'removals'
        self.rpc = rpc
        self.local_device = local_device
        self.operator = operator or local_device

    def remove(self, tailnet_id: str, owner: str, *, confirmed: bool, upper,
               only_device: str | None = None, reason: str = 'operator-removal',
               operation_id: str | None = None, device_ids: list[str] | None = None,
               can_replay_upper: Callable[[], bool] | None = None,
               member_seat: Callable[[], dict] | None = None,
               project_devices: Callable[[dict], None] | None = None) -> dict:
        if confirmed and (not isinstance(operation_id, str) or not operation_id
                          or not isinstance(device_ids, list)
                          or any(not isinstance(device, str) for device in device_ids)):
            self._stale_confirmation()
        owner = owner.removeprefix('user:')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        key = hashlib.sha256(json.dumps([tailnet_id, owner, only_device]).encode()).hexdigest()
        path = self.root / (key + '.json')
        descriptor = os.open(self.root / (key + '.lock'), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            lock_exclusive(descriptor)
            operation = self._remove(path, tailnet_id, owner, confirmed, upper, only_device, reason,
                                     operation_id, device_ids, can_replay_upper, member_seat, project_devices)
            return {key: value for key, value in operation.items() if key not in ('_memberSeat', '_cellProjection')}
        finally:
            unlock(descriptor)
            os.close(descriptor)

    def forget_tailnet(self, tailnet_id: str) -> int:
        """Drop every pending/completed journal entry for a deleted tailnet.

        Each entry is re-read and unlinked under its own operation lock, and
        the lock file itself is kept, so a concurrent ``remove`` on the same
        operation never races the deletion or locks a fresh inode.
        """

        if not self.root.exists():
            return 0
        removed = 0
        for path in sorted(self.root.glob('*.json')):
            descriptor = os.open(path.with_suffix('.lock'), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                lock_exclusive(descriptor)
                try:
                    operation = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue
                if not isinstance(operation, dict) or operation.get('tailnetId') != tailnet_id:
                    continue
                path.unlink(missing_ok=True)
                removed += 1
            finally:
                unlock(descriptor)
                os.close(descriptor)
        return removed

    def _refresh_revision(self, operation):
        # Only an explicit REVISION_CONFLICT response proves the exact request
        # has no committed receipt (Go replays receipts before revision checks).
        if operation.get('revisionConflictProof') != 'authority-rejected-before-commit':
            raise ForwardingSidecarError('No proof of an uncommitted revoke.', code='OPERATION_CONFLICT')
        if operation['role'] != 'authority':
            self.rpc('roster-fetch', {'tailnetId': operation['tailnetId']})
        status = self.rpc('membership-status', {'tailnetId': operation['tailnetId']})
        table = next((row for row in status['tailnets'] if row['tailnetId'] == operation['tailnetId']), None)
        if table is None:
            raise ForwardingSidecarError('Tailnet not initialized.', code='MEMBERSHIP_NOT_INITIALIZED')
        if table['authorityDeviceId'] != operation['authorityDeviceId']:
            raise ForwardingSidecarError('Authority changed; resume on the pinned authority.', code='AUTHORITY_REQUIRED')
        targets = set(operation['deviceIds'])
        identities = operation.get('targetIdentityDigests', {})
        if any(not identities.get(device) for device in targets):
            raise ForwardingSidecarError('Original target identities cannot be proved.', code='OPERATION_CONFLICT')
        rows = {row['deviceId']: row for row in table['members']}
        previous_keys = set(operation.get('targetKeyDigests', []))
        if targets and not previous_keys:
            raise ForwardingSidecarError('Original target keys cannot be proved.', code='OPERATION_CONFLICT')
        for device, row in rows.items():
            digest = _identity_digest(row)
            if ((device in targets and digest != identities[device]) or
                    (device not in targets and row['state'] == 'active' and
                     (digest in identities.values() or _key_digests(row) & previous_keys))):
                raise ForwardingSidecarError('A replacement incarnation requires a separate operation.', code='MEMBER_CONFLICT')
        remaining = sorted(device for device in targets if device in rows and rows[device]['state'] == 'active')
        return {'oldRevision': operation['expectedRevision'], 'newRevision': table['revision'],
                'remainingDeviceIds': remaining, 'alreadyRemovedDeviceIds': sorted(targets - set(remaining)),
                'unselectedDeviceIds': sorted(device for device, row in rows.items()
                    if device not in targets and row['state'] == 'active' and row['owner'] == operation['owner'])}

    @staticmethod
    def _stale_confirmation():
        raise ForwardingSidecarError(
            'Removal confirmation is stale or incomplete; re-run preview and confirm its exact targets.',
            code='REMOVAL_CONFIRMATION_STALE')

    def _table(self, tailnet_id):
        status = self.rpc('membership-status', {'tailnetId': tailnet_id})
        table = next((row for row in status['tailnets'] if row['tailnetId'] == tailnet_id), None)
        if table is None:
            raise ForwardingSidecarError('Tailnet not initialized.', code='MEMBERSHIP_NOT_INITIALIZED')
        return table

    @staticmethod
    def _targets(table, owner, only_device, selected=None):
        return sorted(row['deviceId'] for row in table['members']
                      if row['owner'] == owner and row['state'] == 'active'
                      and (only_device is None or row['deviceId'] == only_device)
                      and (selected is None or row['deviceId'] in selected))

    @staticmethod
    def _normalize_selection(device_ids):
        if (not isinstance(device_ids, list) or not device_ids
                or any(not isinstance(device, str) or not device.strip() for device in device_ids)):
            raise ForwardingSidecarError('deviceIds must be a non-empty list of device IDs.', code=ipc_errors.INVALID_ARGUMENT)
        return sorted(set(device_ids))

    def _selection(self, table, owner, device_ids):
        selected = self._normalize_selection(device_ids)
        active = self._targets(table, owner, None)
        missing = sorted(set(selected) - set(active))
        if missing:
            raise ForwardingSidecarError(
                f'Device IDs are not active devices of {owner}: {missing}', code='DEVICE_NOT_FOUND')
        return selected

    def _remaining(self, table, owner, selected):
        return sorted(set(self._targets(table, owner, None)) - set(selected))

    def _same_targets(self, operation, table, only_device):
        return (operation['authorityDeviceId'] == table['authorityDeviceId']
                and (only_device is None or only_device != table['authorityDeviceId'])
                and operation['deviceIds'] == self._targets(
                    table, operation['owner'], only_device, operation.get('selectedDeviceIds'))
                and operation['targetIdentityDigests'] == {
                    row['deviceId']: _identity_digest(row) for row in table['members']
                    if row['deviceId'] in operation['deviceIds']})

    @staticmethod
    def _same_seat(operation, member_seat):
        """Allow an already confirmed removal to resume after a partial OrgFS write."""
        current = member_seat()
        original = operation.get('_memberSeat')
        if original is None or original.keys() != current.keys():
            return False
        if operation['phase'] == 'orgfs-pending' and not operation.get('selectedDeviceIds'):
            return all(rows.items() <= original[space_id].items() for space_id, rows in current.items())
        return current == original

    def _can_project(self, operation, member_seat):
        if member_seat is None or not self._same_seat(operation, member_seat):
            return False
        table = self._table(operation['tailnetId'])
        if (table['authorityDeviceId'] != operation['authorityDeviceId']
                or table['role'] != 'authority'):
            return False
        identities = operation['targetIdentityDigests']
        target_keys = set(operation['targetKeyDigests'])
        for row in table['members']:
            device = row['deviceId']
            if device in identities and (row['state'] == 'active' or _identity_digest(row) != identities[device]):
                return False
            if row['state'] == 'active' and _key_digests(row) & target_keys:
                return False
        return True

    @staticmethod
    def _finish_projection(path, operation, project_devices):
        """Settle the local write after the Tailnet receipt is durable."""
        if operation['_cellProjection'] == 'pending':
            project_devices(operation)
            operation['_cellProjection'] = 'complete'
            atomic_json_write(path, operation)
        return operation

    def _remove(self, path, tailnet_id, owner, confirmed, upper, only_device, reason,
                operation_id, device_ids, can_replay_upper, member_seat, project_devices):
        try:
            operation = json.loads(path.read_text())
        except FileNotFoundError:
            operation = None
        selected = operation.get('selectedDeviceIds') if operation and confirmed else None
        if not confirmed and only_device is None and device_ids is not None:
            selected = self._normalize_selection(device_ids)
        track_projection = selected is not None and project_devices is not None
        if confirmed and (operation is None or operation['operationId'] != operation_id
                          or operation['deviceIds'] != device_ids):
            self._stale_confirmation()
        if operation and operation['phase'] == 'complete':
            projection = operation.get('_cellProjection')
            if (projection == 'pending' or (projection == 'complete' and confirmed)) and self._can_project(
                operation, member_seat
            ):
                if project_devices is None or selected != operation['selectedDeviceIds']:
                    self._stale_confirmation()
                return self._finish_projection(path, operation, project_devices)
            if confirmed:
                self._stale_confirmation()
        if (not confirmed and operation and operation['phase'] != 'complete'
                and selected != operation.get('selectedDeviceIds')):
            if operation['phase'] not in ('pending-confirmation', 'pending-authority'):
                self._stale_confirmation()
            operation = None
        if operation and operation['phase'] in ('pending-confirmation', 'pending-authority', 'orgfs-pending'):
            seat_required = member_seat is not None and (not operation['deviceIds'] or track_projection)
            if (not self._same_targets(operation, self._table(tailnet_id), only_device)
                    or (seat_required and not self._same_seat(operation, member_seat))):
                if confirmed or (operation['phase'] == 'orgfs-pending' and operation['deviceIds']):
                    self._stale_confirmation()
                operation = None
        if operation is None or operation['phase'] == 'complete':
            tailnet = self._table(tailnet_id)
            if selected is not None:
                selected = self._selection(tailnet, owner, selected)
            targets = self._targets(tailnet, owner, only_device, selected)
            authority = tailnet['authorityDeviceId']
            if authority in targets or (only_device is not None and only_device == authority):
                raise ForwardingSidecarError('Authority cannot be removed; use a transfer maintenance procedure.', code='LAST_AUTHORITY_REFUSED')
            if (operation is not None and not targets and selected == operation.get('selectedDeviceIds')
                    and (selected is not None or can_replay_upper is None or can_replay_upper())):
                return operation
            if self.local_device in targets and only_device != self.local_device:
                raise ForwardingSidecarError('Local device requires an explicit self-leave.', code='SELF_REVOKE_REFUSED')
            operation = {'operationId': uuid.uuid4().hex, 'tailnetId': tailnet_id,
                         'owner': owner, 'deviceIds': targets, 'expectedRevision': tailnet['revision'],
                         'authorityDeviceId': tailnet['authorityDeviceId'], 'role': tailnet['role'],
                         'phase': 'pending-confirmation', 'reason': reason, 'confirmed': False,
                         'targetIdentityDigests': {row['deviceId']: _identity_digest(row)
                             for row in tailnet['members'] if row['deviceId'] in targets},
                         'targetKeyDigests': sorted({digest for row in tailnet['members']
                             if row['deviceId'] in targets for digest in _key_digests(row)})}
            if selected is not None:
                operation.update(selectedDeviceIds=selected, membershipAction='preserved',
                                 remainingDeviceIds=self._remaining(tailnet, owner, selected))
            if member_seat is not None and (not targets or track_projection):
                operation['_memberSeat'] = member_seat()
            atomic_json_write(path, operation)
        if selected is not None:
            if '_memberSeat' in operation and (
                project_devices is None or member_seat is None or not self._same_seat(operation, member_seat)
            ):
                self._stale_confirmation()
            operation['remainingDeviceIds'] = self._remaining(self._table(tailnet_id), owner, operation['deviceIds'])
        if operation['phase'] == 'revision-conflict':
            operation['revisionRefresh'] = self._refresh_revision(operation)
            operation['phase'] = 'revision-confirmation'
            atomic_json_write(path, operation)
            # Even confirmed=True must first return this new preview. No
            # automatic retry or target expansion follows a conflict.
            return operation
        if operation['phase'] == 'revision-confirmation':
            if not confirmed:
                return operation
            refresh = operation['revisionRefresh']
            operation.setdefault('revisionAudit', []).append(refresh | {
                'confirmedAtMs': int(time.time() * 1000), 'operator': self.operator,
                'operatorDeviceId': self.local_device})
            operation['expectedRevision'] = refresh['newRevision']
            operation['pendingDeviceIds'] = refresh['remainingDeviceIds']
            operation['phase'] = 'tailnet-pending'
            operation['confirmed'] = True
            operation.pop('revisionConflictProof', None)
            atomic_json_write(path, operation)
        local_zero_target_leave = (
            not operation['deviceIds'] and only_device == self.local_device
            and owner == self.operator.removeprefix('user:')
        )
        requires_authority = (
            operation['role'] != 'authority' and operation['deviceIds'] != [self.local_device]
            and not local_zero_target_leave
        )
        if not confirmed and not operation['confirmed']:
            if requires_authority:
                operation['phase'] = 'pending-authority'
                atomic_json_write(path, operation)
            return operation
        operation['confirmed'] = True
        if requires_authority:
            operation['phase'] = 'pending-authority'
            atomic_json_write(path, operation)
            return operation
        if operation['phase'] in ('pending-confirmation', 'pending-authority'):
            # Persist confirmation before doing any destructive upper-layer work.
            operation['phase'] = 'orgfs-pending'
            atomic_json_write(path, operation)
        if operation['phase'] == 'orgfs-pending':
            if selected is None:
                upper()
            operation['upperLayerReceipt'] = 'committed' if selected is None else 'preserved'
            operation['zenohDeny'] = 'not-implemented-0.5.5.1'
            operation['phase'] = 'tailnet-pending'
            atomic_json_write(path, operation)
        if operation['phase'] != 'tailnet-pending':
            return operation
        pending_targets = operation.get('pendingDeviceIds', operation['deviceIds'])
        if not pending_targets:
            operation['tailnetUnchanged'] = True
        else:
            params = {key: operation[key] for key in (
                'operationId', 'tailnetId', 'expectedRevision', 'reason')}
            params['confirmed'] = True
            params['deviceIds'] = pending_targets
            try:
                operation['result'] = self.rpc('member-revoke', params)
            except ForwardingSidecarError as error:
                if error.code == 'REVISION_CONFLICT':
                    operation.update(phase='revision-conflict', confirmed=False,
                                     revisionConflictProof='authority-rejected-before-commit')
                    atomic_json_write(path, operation)
                raise
        operation['phase'] = 'complete'
        if selected is not None and '_memberSeat' in operation:
            operation['_cellProjection'] = 'pending'
        atomic_json_write(path, operation)
        if operation.get('_cellProjection') == 'pending':
            if not self._can_project(operation, member_seat):
                self._stale_confirmation()
            return self._finish_projection(path, operation, project_devices)
        return operation
