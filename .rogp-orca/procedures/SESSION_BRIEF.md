# Session handoff

Date the handoff with time and zone. Before acting, recheck branch, pull request and issue status against the recorded revision.

Use one deliverable and one acceptance check per brief. Record the current commit, active worktree, relevant profile revision, completed actions, evidence and next step. Resolve the shared hub beside the main checkout or pass its path with `--hub`.

```sh
python3 .rogp-orca/tools/session.py bind my-brand --task website
python3 .rogp-orca/tools/session.py prepare prepare-session --goal "Review the homepage"
python3 .rogp-orca/tools/session.py budget --context-tokens 150000
python3 .rogp-orca/tools/session.py record homepage-r1 --step "Reviewed the brief" --verification "Checked the source" --next "Build the preview"
python3 .rogp-orca/tools/session.py prepare prepare-session --resume homepage-r1 --goal "Build the preview"
```

`prepare --resume` checks the checkpoint against the current HEAD with the context engine: a stale, diverged or unknown checkpoint is refused unless you pass `--accept-stale`, and the packet states the freshness and the files changed since. The successor confirms the last proof and next action with `python3 .rogp-orca/tools/rogp_context.py handoff accept <checkpoint> --last-proof "..." --next "..."`.

Preview the packet before launching a successor. Add `--agent` and optionally `--model` for an authenticated executor. Select a profile revision with `--profile-revision`. The packet limit is 32 KiB. Prepare a checkpoint at 150,000 context tokens and rotate by 200,000 or earlier for a smaller window. When usage is unavailable, hand off at the next verified stage. Confirm the new session can identify the last proof and next action before archiving its predecessor.

## Codex context watcher

Run `python3 .rogp-orca/tools/watch_context.py "$ROLLOUT" --thread "$THREAD" --checkpoint "$CHECKPOINT" --goal "Continue the recorded task" --watch` inside the Orca worktree. Set `ROLLOUT` to the Codex JSONL for that exact session and `THREAD` to its session ID. The watcher reports the active turn, the latest request usage and the budget action. It waits for a completed turn and a matching checkpoint.

When recording that checkpoint, pass `--source-thread`, `--source-turn`, `--profile-id`, `--profile-revision` and `--profile-task` to `session.py record`, along with the result, verification and next action. After confirming the observer and the profile binding, use `--apply` to open the successor in the same worktree. A reservation in the Git worktree metadata prevents duplicate launches. If delivery is unverified, inspect the Orca workspace before retrying.

The measurement uses the last request's token count from Codex. Keep the checkpoint and the previous session available while validating the successor. Use a manual checkpoint for clients without a verified telemetry adapter.
