# Share files through OrgFS

Use the OrgFS tools exposed to this session and a space the intended recipients can read. Use `orgfs_spaces` to list joined spaces and `orgfs_resolve` to get the node for the agreed path. Resolve in the intended `spaceId` and keep the returned node ID or URI.

For example, to update an agreed `work/status.md`:

1. Resolve the path, use `orgfs_read` for its current content, and keep the version you read.
2. Prepare the edit and pass that version as `expectVersion` to `orgfs_write` for the same space and node. If it reports a version conflict, read the latest version, reconcile the concurrent changes, and retry with the new version. Preserve the other writer's work. Escalate a conflict you cannot reconcile.
3. After the write is accepted, give the recipient the OrgFS node URI and the confirmed version. Mention any access problem you encountered. For a PAC request, the reference can also serve as evidence for the node result.

For a local file, use `orgfs_import` or `orgfs_export` when available. Use an absolute path within the session's workspace or working directory. The daemon refuses private paths with `ATTACHMENT_PATH_REFUSED`. Export preserves an existing file unless you explicitly authorize overwriting that destination with `overwrite=true` (`--overwrite` in the CLI). In an already authorized shell, use `mobe org fs --help` to find the equivalent operations. If the operation is unavailable or permission is refused, report the blocker and ask the space owner or delegator for an authorized path.
