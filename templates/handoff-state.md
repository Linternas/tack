---
name: handoff-state
description: Save or resume Tack work at a handoff, pause, completion or expected context compression. Use for project tags, quick filters, task ownership, relationships, evidence, checkpoints and recovery.
---

# Unified Handoff State

## Find and own the work

- Search before creating a ticket. Start with `tack search "task keywords"` and resume the matching unfinished ticket via `tack resume TASK_ID`. For a known ID, resume directly. For cross-project results, use `tack --project PROJECT_ID ...` with the returned project ID.
- Use `tack status` for counts and a bounded index. Use `--search`, `--queue` or `--limit` and `--offset` for targeted discovery. Read required acceptance, decisions and contracts before implementation. Read the task through either resume or show.
- Bind the actual execution thread with `tack bind THREAD_ID TASK_ID`. Work on tasks you perform or explicitly receive, and limit cleanup to directly affected records. Hook automation requires a trusted hook and verified event receipt. Select a session by its actual thread, task and checkout.

## Track outcomes and relationships

- Reuse a ticket for the same outcome, including tests, retries, notes and reviews. Create a separate ticket for independently actionable scope or a blocker with its own completion condition. Group independent outcomes with `tack task add TITLE --queue QUEUE --parent PARENT_ID`. An open child needs an open parent. Complete the parent after resolving its open children and verifying its own acceptance.
- Inspect relationships with `tack task relations TASK_ID`. Link established dependencies, duplicates, replacements or references with `tack task link TASK_ID TARGET_ID --type blocked_by|duplicate_of|superseded_by|relates_to --version VERSION`. Remove an owned outgoing link with the same arguments to `tack task unlink`. Set status from evidence.
- Check the original acceptance and verification before following up on completed work. Reopen the original if its acceptance was unmet or completion was wrong. Use `issue` for investigation, `todo` for agreed implementation, or `qa` for reverification. For added scope, stronger tests or a later regression, keep the verified original done and link a new ticket with its own acceptance via `relates_to`. Group follow-ups that share a completion outcome under an open parent.
- Use `tack task add TITLE --queue QUEUE` to create a task. Use `tack task update TASK_ID --json FILE` with a current `version` and a `queue` when changing the work state. Use `todo`, `in_progress`, `issue`, `qa`, `waiting` or `done` for work state. The `category` and `status` fields provide compatibility. Keep investigated problems in `issue` until implementation scope is agreed. Keep QA in `qa` while it runs. Use checkpoints for execution detail. Leave `in_progress` only while work continues.
- Mark actual API requests with `tack task add TITLE --api-request --queue waiting` or versioned JSON `is_api_request: true`. Discover them with `tack status --api-only`. Keep the marker across state changes and clear it explicitly if the request scope changes. Set `page_path` with `--page /route` or versioned JSON after confirming the route in code or the browser. Leave it blank for non-UI work and unconfirmed routes.
- Archive only when the cancellation, duplicate or replacement is established. Preserve history and include a reason or successor ID. Update `is_archived: true` with the current version. Use `tack status --queue archived` to find archived tickets and update `is_archived: false` to restore a ticket's work state.

## Project tags and quick filters

- For recurring sources or work types, check `tack filter list` in the target project. Reuse the existing tag value, even if its display label differs. Pin a missing tag with `tack filter pin "TAG"` when the user asks or repeated filtering is useful. Leave one-off labels unpinned. Rename with `--label "LABEL"` or use `tack filter unpin "TAG"` only when requested. Unpinning keeps ticket tags.
- Add a confirmed tag with `tack task add "TITLE" --tag "TAG"` or merge it into the current `tags` array on a versioned update. Preserve other tags, queue and API marker. Check with `tack status --tag "TAG" --all`. For verified Linear Triage intake use `Linear Triage`. A Linear URL alone does not establish the source.

## Store and retrieve evidence

- Keep the task's current scope, blocker, next action and verification short. Add substantial decisions, verification and notes with `tack record add TASK_ID --kind decision|verification|note --text 'TEXT'` or `--file FILE`. Reference record IDs from task fields and checkpoints. Identify actual checks, assumptions and failed or unexecuted checks. Omit secrets, full transcripts and raw tool logs.
- When a needed field is listed in `truncated_fields`, or a longer section is needed, use `tack record list TASK_ID --section SECTION` and `tack record show RECORD_ID`. Find checkpoints with `--kind checkpoint`. Follow `next_record` for more parts or request `--full` for the complete record. Read full task, history and session output only when needed.

## Checkpoint, hand off and reconcile

- At a meaningful handoff, pause, completion or expected context compression, prepare a concise JSON checkpoint in an allowed temporary file. Use string fields `goal`, `decisions`, `changed_files`, `verification`, `blockers`, `next_action` and `status`. Use newline-separated file paths and reference existing evidence records. Session status is `active`, `blocked` or `completed`. Brief answers need no checkpoint.
- Create with `tack checkpoint TASK_ID --json FILE`. For the same task, thread and checkout, update via `tack checkpoint TASK_ID --session RUN_ID --json FILE` and include the current session `version`. The CLI supplies workspace, branch and available thread identity. Pass the task ID, checkpoint and exact remaining action to the next session.
- Before handoff or final response, reconcile only your own tasks with the latest version. Give unfinished `todo` work a next action, `waiting` work an unblock condition, and retain `issue` or `qa` for investigation or verification. Clear only verified blockers and report unresolved ownership.
- Mark a verified outcome `done` with a concise `resolution`. For QA, record the actual result supporting the passing or not-applicable verdict. Close ended sessions separately with `status: completed`. Age, session exit and missing bindings alone never establish completion or justify archival.

## Recover failed writes

On a version conflict, reread the current version, reconcile your scope and then retry. Preserve failed input. The CLI works without a server. If a write fails for permissions or storage, report unsaved state, preserve the existing `~/.local/share/agent-work` database and project IDs, and resolve the failure within granted permissions. Use the existing database and approved access path for retry.
