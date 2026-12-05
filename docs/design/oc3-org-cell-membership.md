# OC3 organization cell membership

An organization cell is owned by one `user:u.<sub>` authority. The OrgFS
directory space's owner and active member rows determine organization
membership. The owner actor maintains the roster, and the Tailnet authority
manages device access. Member daemons keep a read-only projection and can
announce only their own device.

Roster entries use `uidRef`, `username`, `role`, `joinedAtMs`, and device
records. The owner actor enforces unique device identifiers and a 64-member
limit. A completed device-only removal preserves the member's identity and
removes the device proof that matches the Tailnet receipt. A member can keep
an OrgFS seat with no devices. A confirmed whole-member removal revokes the
member's directory and ACL access. An unreadable membership table leaves
membership unknown.

For a first join, the daemon checks the local device record against the
signed-in owner and serving node. The invitation must name that owner. A
sub-organization also requires current ancestor membership and matching
OrgFS space and Tailnet bindings. After those checks and workflow validation,
the daemon consumes the local invitation token by its digest. The Tailnet
authority separately redeems the addressed device ticket. A consumed local
invitation is refused on replay, including after a partial bootstrap. See
[KP-171](../reference/known-problems.md#kp-171-接受邀请在一次性-token-消费之后失败重试只得到-invite_consumed).

The invitee joins the directory with `rw` access and the ACL space with `ro`
access, then publishes its own device record. The inviter can read the
replicated `clientPublic` and `serverPublic` values from its OrgFS directory.
Owner-cell roster updates and user signing-key registration are separate
operations. Casdoor remains available for login compatibility and historical
reads.
