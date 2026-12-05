# Connect a Lark App

Use a signed-in, serving mobe home and an existing agent that can respond. Confirm the App, tenant, agent, and test chat with the user. Adding an adapter, granting permissions, routing and delivery are separate steps.

1. Inspect `mobe adapter list --json`. Run `mobe adapter add ADAPTER` to follow the official onboarding flow, or register an existing App with `mobe adapter add ADAPTER --app-id APP_ID --secret-file PRIVATE_FILE`. Use an owner-controlled private file for the secret, never chat or a command argument containing the value. Let the authorized user complete all Lark browser steps. Do not create a second App if the result of the first attempt is unknown.
2. Run `mobe adapter scopes authorize ADAPTER --interactive` when the user approves the scope request. Have the tenant administrator approve it in Lark, then run `mobe adapter scopes check ADAPTER --json`. Verify the required permissions. Read `mobe adapter status ADAPTER --json` and, if it is not running, start it with `mobe adapter start ADAPTER` after confirming with the user.
3. Invite the bot to the agreed test chat and have an authorized person send a test message or mention the bot. Run `mobe adapter route candidates ADAPTER --json`. Ask the user to confirm the observed chat before setting a default outbound route; that route can receive later messages.

   ```text
   mobe adapter route add ADAPTER ROUTE=NATIVE_CHAT_ID --default
   mobe adapter route list ADAPTER --json
   ```

4. Bind inbound delivery to the selected agent. Read `mobe agent cell show AGENT --json` and note the returned `cell.revision`. In a new `CELL.json` fragment, copy `members` and `params` from `cell`, preserving existing entries. Append `{"ref":"lark","role":"adapter"}` to `members` using a free member ref (here `lark`). In `params["cell.members"]`, add the matching entry `"lark": {"adapter":"ADAPTER"}` with the actual adapter name. Do not copy read-only fields or the output envelope into the fragment. An adapter must not be claimed by two agents' cells.

   ```text
   mobe agent cell apply AGENT --expected-revision REVISION --file CELL.json
   mobe agent cell show AGENT --json
   mobe adapter list --json
   ```

   Re-read and reconcile if the revision changed. Verify the association, not just that a cell write returned successfully.
5. Have the user send another approved test message from Lark. Verify that the intended agent received it and that the reply appeared in the same Lark chat. An authorized test message, not a successful App registration, scope check, or mock, is the evidence for a round trip. If Lark approval, instructions for the installed version, or a real test chat is missing, report the blocked step.

For platform-side App creation and troubleshooting, open `docs/guides/lark-app-onboarding.md` in the public mobe repository identified in [Setup and diagnostics](setup.md#find-the-official-source).
