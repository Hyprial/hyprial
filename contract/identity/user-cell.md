# User Cell document

A User Cell uses the existing `mobe-cell/v1` envelope with `kind: "user"`.
The current single-issuer design derives `uid = "u." + sub` from the committed
home binding. The binding is `{"type":"subject","value":uid}`, the authority is
`"user:" + uid`, and the document ID must equal `subject_cell_id("user", uid)`.
Changing the display name preserves that ID.

The scope is `{"kind":"owner","org":null}` and permissions is an empty object.
Each member has exactly a device ID in `ref` and `"device"` in `role`.
The initial member list can be empty. Duplicate device references are invalid.
The `params` map contains the canonical public `user.issuer` string.
The codec checks the exact envelope, binding, scope, member and parameter
fields before constructing a Cell. The existing Cell limits on size,
revision, timestamp and JSON values apply.

A reader recomputes the Cell ID and matches both issuer and subject to its
committed identity. The serving subject, issuer and OrgFS writer must also
match the pinned home account. Missing or inconsistent binding facts prevent
User Cell admission. The document must come from the expected path in that
writer's owner-home. The trusted authority-to-writer binding must resolve
to the local OrgFS writer, and every observed document author must equal
that writer. At least one author is required. The same identity check applies
when creating a local intent or restoring it from cache.

The [zero-member document](../../tests/daemon/cells/user/fixtures/zero-member.json)
and [admission cases](../../tests/daemon/cells/user/fixtures/cases.json) are
executable examples. Login orchestration, device registration and delivery
configuration are tracked in implementation plan #147.

## Device membership records

UC06 stores one signed record per `(uid, deviceUid)` with the exact fields
`authority`, `issuer`, `device`, `generation`, `state`, `keyId`, `publicKey`,
`purpose` and `signature`. `purpose` is the fixed value
`mobe-user-device-membership-v1` and is included in the domain-separated
signature input. A record is accepted only for the bound authority and issuer,
an active device id, a positive generation, and the `active` or `revoked`
states. Private keys are never part of the record.

The UC06 registry merges verified records by device. A higher generation
replaces a lower one, a same-generation revocation wins, and a same-generation
public-key disagreement is a conflict with no active member. A later verified
generation repairs that conflict. This slice provides the merge core. The
onboarding and messaging callers that persist or project the registry are
tracked by the later User Cell slices.

## Owner storage and replication

Reading owner storage never creates a space. Writers choose the lowest ID among
the owner's eligible homes. A home is named `mobe-home`, has the immutable
`mobe-owner-home` kind, and its sole active member is the space owner. The
local write path and incoming metadata admission enforce the same membership.
An interrupted initial create can adopt an untagged, private home.

The daemon commits the encoded Cell and its dirty flag together in SQLite.
Writing the local OrgFS document clears that flag. An independent receipt
identifies another admitted holder that supplied the same content vector
and whose metadata and tree cover the observed local version. The receipt is
bound to the exact encoded Cell and survives a restart. When a revision has
no such receipt, replication remains pending, including while the device is
offline. A later change starts a fresh confirmation. A receipt records a
past observation of that revision on the named holder.

## Login and restart

Both login completion modes commit the same zero-member User Cell after the
identity transaction has committed a trusted issuer, subject and login generation.
A device, organization, Agent or model connection is unnecessary. The daemon replays
the local commit on startup after an interruption, before starting the actor runtime.
Recovery is fail-closed: an inconsistent pinned home binding or an unreadable,
incompatible or unwritable cache stops startup with `daemon.start.failed`. The
diagnostic code is `USER_CELL_AUTHORITY_UNBOUND` for a missing or inconsistent
binding, `USER_CELL_CACHE_UNREADABLE` for an unreadable cache, and
`USER_CELL_RECOVERY_FAILED` for another recovery failure. The daemon never ignores
the failure or replaces the existing cache. After the operator restores the matching
binding or repairs the cache, the next startup replays the commit and starts normally.
Reauthentication for the same issuer and subject preserves the existing Cell ID, revision and members, including
when the display name changes. Logout leaves the permanent account binding in
place. A retired login cannot create a cell or report its storage status.

For an authenticated, bound account, `onboarding.status` can include `userCell`
with `cellId`, `localRevision` and `replication`. The value `pending` means that
the daemon has committed the revision locally. The value `confirmed` requires
a stored receipt for that same document from another admitted holder. Device
readiness remains in `deviceReady`. When evidence for the current account is
unavailable, the response omits `userCell`. Reading status never creates a Cell
or contacts a peer.

## Switching the receiving device (UC08)

An owner selects one registered active receiving device and a resolvable delivery
target. A switch names the expected configuration revision. The old device
stops accepting new pushes before the new device takes over. An outstanding
push whose outcome is unknown is reconciled against its original operation
and device. A switch stays pending while that outcome cannot be established.
Local UID inbox enqueue remains available throughout the handoff.

The optional `user.delivery` value contains `device`, positive integer `epoch`,
and the two local configuration names `adapter` and `route`. The recipient
must be an active device member. The daemon resolves the named route on the
receiving device. A zero-member User Cell has no delivery configuration.

The first selection uses a revision of the admitted owner roster. The
selected device checks its route and signs the choice. Each registered
device can durably approve one first choice. A majority of the same roster,
including the selected device, prevents two competing first choices from
both being installed. Subsequent transfers need the current receiver and
the new receiver. The destination signs its readiness for the proposed
revision and target. The old device durably fences admission and signs its
settled operation receipts for that successor. An unresolved native outcome
keeps the fence in place. The destination verifies the proof, updates the
Cell with its expected revision and installs the receipts before accepting
work. Replaying the same handoff restores an interrupted installation.
Receipt snapshots travel between the owner's devices outside the Cell document.

The sender records the operation and original device before the first push.
Retries query that device or a successor holding its transferred receipts.
Each terminal reply is signed for the operation fingerprint. A gateway
without conclusive evidence of an earlier native post leaves that operation
pending. Public message producers switch to this internal path in UC11.
