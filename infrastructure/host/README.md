# Host files (proposal, not installed)

These files exist so they can be reviewed. Nothing here has been installed or run. Installation is part of G3 step 6 and needs explicit approval.

| File | Destination | Owner and mode |
|---|---|---|
| `run-agent` | `/opt/traceops/bin/run-agent` | `root:root`, `0755`, parent directories not writable by `traceops-agent` |
| `sudoers-traceops-agent` | `/etc/sudoers.d/traceops-agent` | `root:root`, `0440`, checked with `visudo -cf` |

The agent user must never own, or be able to write to, the wrapper or any directory above it. See `docs/architecture/g3-deployment-plan.md` for the user, directories and rollback.
