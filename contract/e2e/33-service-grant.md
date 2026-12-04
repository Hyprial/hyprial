# E2E-033: service grants over real OrgFS and Tailcat sidecars

## Preconditions

- [REAL ENV] Use an attended POSIX terminal, three approved staging test
  accounts, and a separate browser session for each role (A, B, C).
- Build `mobe-tailcat` and `mobe-tailcat-labrelay` from the checkout under
  test. Point `MOBE_TAILCAT_BINARY` and `MOBE_TAILCAT_LABRELAY` at those
  executables. The runner uses the checkout's mobe or the explicit `MOBE_BIN`.
- Supply the approved staging OIDC issuer and its public device-flow client ID,
  or pass `--profile /path/to/staging/profile.json` with an approved staging
  network profile. The runner refuses the built-in production issuer.

```sh
uv run --python 3.12 python contract/e2e/run-service-grant.py \
  --issuer "$STAGING_OIDC_ISSUER" --client-id "$STAGING_OIDC_CLIENT_ID"
```

The runner writes the resolved profile to three independent private homes,
then runs `mobe login --no-open --json` in each. The three committed OIDC
subjects, owners and device IDs must be pairwise distinct. The runner
checks each profile before starting its serving daemon and again before
restarting Bob. Staging OIDC is used during attended login. The data plane
uses private Unix sockets, loopback TCP, and the owned local labrelay.
Missing prerequisites are BLOCKED. Failed commands or assertions are FAIL.

Alice's backend is a real loopback TCP echo server. A private Unix bridge
reads the PROXY v2 TLV `0xE0` and forwards the stream to that server. The source
provider uses a random fixture value under `API_KEY`. The recipient reads `KEY`
at the public `entryId` through `read_user_provider_value` and compares the
value in memory. Evidence records outcomes, selected entry metadata and fixture
record digests. Verification links and codes stay in the attended login terminal.

## Steps

1. Log in as Alice (A), Bob (B), and Carol (C), then start their daemons. Alice
   creates `group-demo`. Bob and Carol join using links issued to their committed
   owners. The runner calls `org.invite` on the local daemon to keep the link
   out of hosted short-link minting, then passes it to `mobe org join -` over
   stdin and checks all four bootstrap steps. Require three replicated device
   rows on every node with matching owner and device records and an encryption
   public-key pair.
2. Expose Alice's echo port with PROXY v2. Share a dedicated OrgFS service catalog
   with Bob and Carol and configure the protected manual service routes. Require
   both mappings to accept and then close the connection before any grant,
   without reaching the TCP backend. Remove only Bob's manual override.
3. Create Alice's source provider entry and grant the port to Bob's exact
   `<owner>/<deviceId>` as `echo-bob` with `--credential e2e-gateway:API_KEY`.
4. Independently wait for Bob's effective received grant and its derived guide.
   Select the unique received row by org, committed grantor, and full `grantId`.
   Require `serviceName=echo-bob` and `connected=false`, with no `echo-bob`
   mapping in `org service list` before connecting. Require `keyStored=true`,
   a public `entryId`, and one stored grant provider containing the same value
   under `KEY`. Record Alice's `service.grant.key_unavailable` events.
5. Connect Bob and hold a real echo stream. Require Carol's manual mapping to
   remain denied. Compare the observed PROXY peer key with Bob's persisted
   roster `clientPublicByServer[aliceServerPublic]`. If early Key unavailable
   events exist, require a 31-second quiescent window after admission and verify
   that the earlier events remain in the log.
6. Rotate Alice's source value and renew the grant. Require the same `grantId`,
   the same `entryId` with the updated `KEY`, one provider entry, the same local
   mapping port, and a successful echo on the original stream.
7. Revoke Bob's grant. Measure held stream closure, fresh connection denial,
   provider removal, service-list removal, and `service.grant.withdrawn`
   separately.
8. Grant `@members`. Require Carol to receive the exact effective row and echo
   through her manual mapping. Revoke it and require the next connection to close.
9. Add another effective members grant, unexpose the port, and require every
   grant document for the port to have `revokedAtMs` and the exposure to be absent.
10. Re-expose and issue a fresh credentialed grant to Bob. Record the stored
    `KEY` and provider metadata checks, then stop and restart only Bob's daemon.
    Require the same effective received grant with `keyStored=true` and the same
    `entryId`, matching fixture record digests, the expected service, and no
    duplicate provider rows.

## Assertions

- Three distinct committed devices publish usable encryption public-key pairs
  through real OrgFS replication. Three distinct committed user subjects and
  owners verify the staging account assignment.
- The exposure denies both manual recipients before the backend. A direct
  device grant admits Bob while Carol remains denied.
- Bob's exact received row identifies the stored `KEY` with correct value, and
  the derived service is visible before connecting. The observed inbound peer
  key matches Bob's roster key for Alice.
- Renewal preserves the grant, entry and held connection. Revocation closes
  held and fresh streams and withdraws Bob's Key and service. The `@members`
  grant independently admits and then denies Carol.
- Unexpose revokes all grants for the port. Bob's restart preserves the derived
  service, received `entryId` and fixture record digests without duplicates.
- The runner records phase outcomes and publishes one final verdict with its
  evidence and matching exit status after checking daemon and labrelay shutdown.
  An unconfirmed shutdown yields FAIL and retains the private run root. A
  confirmed nonzero labrelay exit yields FAIL and permits root cleanup.

The evidence JSON is written under `e2e-artifacts/` or the configured
`MOBE_E2E_ARTIFACTS` directory. The runner describes a single-host loopback
service scenario with attended staging login. Separate hosts and non-local
DERP are outside this runner's topology.
