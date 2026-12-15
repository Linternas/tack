<div align="center">

# Tack

**Local tickets, verification records, and agent handoffs**

**English** · [한국어](README.ko.md)

[Quick start](#quick-start) · [Ticket board](#ticket-board) · [QA reports](#qa-cases-and-run-reports) · [Project data](#projects-and-data) · [Updates](#updates)

</div>

Tack stores tickets, decisions, verification evidence, and session checkpoints in a SQLite database per project. Open a ticket from a new terminal or agent session to recover its acceptance criteria, dependencies, and next action. The CLI works on its own, and the dashboard makes the same project records available in a browser.

## Quick start

Use macOS, Linux, or WSL with Node.js 18+, Python 3.11+, and Git. After installation, the CLI and dashboard run on the Python standard library.

```sh
npx --yes github:Linternas/tack setup

cd /path/to/project
tack init
tack task add 'Fix the login error' --queue issue --page /login
tack status
tack dashboard --port 8788
```

Open the [local dashboard](http://127.0.0.1:8788). You can use the CLI while the dashboard is stopped.

With the optional Autonomy integration installed, use **Autonomy 전체** to connect projects and switch teams. Each connected workspace has its own worker and keeps running while you view a different project. Run `python3 -m autonomy install` from the Autonomy checkout, then restart `tack dashboard`. To link an existing local database, run `python3 -m autonomy --workspace /path/to/original-folder connect` from that checkout. [Open workspaces](http://127.0.0.1:8788/autonomy/)

### Open Tack from the macOS Dock

With the Tack CLI and Xcode Command Line Tools installed, run `tack app install` in the project you want to open by default. It builds `~/Applications/Tack.app` and pins it to the Dock. Use `--port 8788` to choose a port or `--no-dock` to skip pinning.

Click the Dock icon to reuse a local Tack server or start one on demand. ⌘W closes the window. Click again to reopen it. ⌘Q also stops the server if the app started it. Servers launched in a terminal stay running. The installer does not register a login item.

The app uses the installed CLI at launch. To refresh the native launcher or change the default workspace or port, quit the app and run `tack app install` again.

### Resume work in another session

```sh
tack search 'login error'
tack resume TASK_ID
tack bind ACTUAL_THREAD_ID TASK_ID
tack record add TASK_ID --kind verification --text 'Reproduced the login error and passed the relevant tests'
tack checkpoint TASK_ID --json /tmp/checkpoint.json
```

Write the minimum context the next session needs in the checkpoint. To update an existing session, use `--session RUN_ID` and include the current session `version` in the JSON.

```json
{
  "goal": "Fix the login error",
  "decisions": "Apply the existing input validation rules",
  "changed_files": "src/login.ts",
  "verification": "Login unit tests passed",
  "blockers": "",
  "next_action": "Check the failure message in the browser",
  "status": "active"
}
```

`tack status` shows counts and up to three recent tickets and three sessions by default. Use `--limit` and `--offset` to page through tickets. Read the ticket's acceptance criteria and evidence before acting.

```sh
tack record list TASK_ID --kind verification
tack record show RECORD_ID
tack task show TASK_ID --section acceptance --full
tack search 'login' --all-projects
```

### Agent setup

The installer adds a short Tack workflow to the managed block in global `AGENTS.md` and installs the `handoff-state` skill for relationships, evidence, recovery, and checkpoints. In supported environments, trust the Codex hook and use `tack doctor` to confirm that Tack has received events. Record decisions, verification, and ticket completion explicitly. A session and its ticket have separate completion states.

## Ticket board

| View | What you can do |
| --- | --- |
| Tickets | Search and filter tickets, read evidence, and inspect related work |
| Notes | Search and edit project notes |
| Resume and sessions | Read checkpoints linked to tickets and view ended sessions |
| QA workflow | Manage cases and review run reports |
| Execution history | Inspect stored goals, role runs, direct Codex runs, and collected usage |
| Archived documents | Read imported source documents and their references |
| Projects | View registered projects and archive or restore them |

Click anywhere on a ticket row to open the right-hand drawer. Read the next action, verification, and evidence there. Click outside the drawer or use **Back to list** to close it. The detail view fills the screen on narrow displays. Copy the current dashboard URL to reopen the selected ticket.

The six work queues are `todo`, `in_progress`, `issue`, `qa`, `waiting`, and `done`. The API request marker and archive flag are independent fields. Completing a ticket requires a resolution. Completing QA also requires an observed result and verdict.

- **Tags (태그).** Add comma-separated tags in the editor and select one on the board. A tag such as `Backend API change` can group requests across the Issue and Waiting queues.
- **Quick filters.** On the ticket board, open **필터 설정** to pin up to 20 tags per project, optionally rename their buttons, or hide the API and external request filters. Choose a pinned tag to filter any queue or prefill a new ticket. Removing a shortcut keeps existing ticket tags. Use `tack filter pin "Linear Triage" --label "Triage"` to change its display label. `tack filter unpin "Linear Triage"` removes only the shortcut.
- **External issue (외부 이슈 URL).** Paste the HTTPS URL of an issue you filed in another tracker. Tack stores the link locally, exposes it in the drawer, and marks the ticket **External request filed (외부 요청 완료)**. Create and manage the issue in the external tracker. Clear the URL to remove the marker.
- **Archive (보관함).** Archive a ticket from the Issue or Waiting list or from its detail view. Archived tickets appear in the separate **Archive** filter. Regular lists, including All tickets, and queue counts cover unarchived tickets. Toggle the Archive filter again to return to the previous view. Restoring a ticket returns it to its original queue. For older archives, Tack recovers the previous state from history when available and falls back to QA or Issue based on the stored category.

```sh
tack status --queue in_progress,todo --limit 10
tack status --api-only --all
tack filter list
tack filter pin "Linear Triage"
tack task add "Review incoming issue" --queue issue --tag "Linear Triage"
tack status --tag 'Backend API change'
tack status --external-requested
tack status --queue archived
tack task add 'Verify the error state' --parent PARENT_ID --queue qa --page /login
tack task relations TASK_ID
```

Use **Settings → Theme (설정 → 화면 테마)** to switch between the light **Paper (문서)** and dark **Classic (클래식)** themes. The browser remembers the selection across the dashboard.

### Evidence and code maps

In **Evidence (근거 문서·티켓)**, link to a repository-relative path, an allowed external absolute path, an archived document as `archive:DOC_ID`, or an HTTPS URL. Tack renders Markdown and previews HTML in an isolated frame that restricts scripts and external resource loading.

Tack reads repository files under the project's approved evidence roots. Supplying `--source-root` replaces that list, so include every root you want to keep.

```sh
tack init --source-root docs --source-root src
tack document import docs/spec.md --kind work
tack document show DOC_ID
```

For sources outside the repository, allow the file or directory for the project and store the file's absolute path on the ticket. External permissions are separate from repository evidence roots.

```sh
tack document allow "$HOME/Downloads/openapi.yaml"
tack document allow "$HOME/Downloads/api-specs" --directory
tack document allowed
tack document revoke "$HOME/Downloads/openapi.yaml"
```

**Code impact and screen flow (코드 영향 범위 · 화면 흐름)** links code nodes to screen branches. Select either side to highlight the other. The evidence table shows file paths and line numbers, and the map flags differences between its recorded revision and the current checkout.

```sh
tack map set TASK_ID --json /tmp/task-map.json
tack map show TASK_ID
```

A map uses `version` (start at `0`), the full Git commit SHA in `revision`, and `nodes`, `edges`, and `flows`. Use `node_ids` to link a screen branch to its code nodes. Replace the sample commit and paths with verified values.

```json
{
  "version": 0,
  "revision": "0000000000000000000000000000000000000000",
  "nodes": [
    {"id": "screen", "kind": "route", "label": "Request list", "ref": {"path": "src/requests/page.tsx", "line": 12}},
    {"id": "query", "kind": "hook", "label": "useRequests", "ref": {"path": "src/requests/queries.ts", "line": 26}}
  ],
  "edges": [{"from": "screen", "to": "query", "label": "Load requests"}],
  "flows": [
    {"step": "Open the list", "condition": "The response contains no rows", "outcome": "Show the empty state", "kind": "code", "node_ids": ["screen", "query"], "ref": {"path": "src/requests/page.tsx", "line": 34}}
  ]
}
```

## QA cases and run reports

**QA Workflow (QA 워크플로우)** opens **Run reports (실행 보고서)** by default. Use **Cases (케이스)** to manage cases and the board's **QA** queue for tickets awaiting manual verification. On a linked ticket, the drawer shows relevant cases and recent results. Edit manual cases in Tack. Edit imported cases at their source and import a new version.

Run tests in the project, convert the result to Tack's versioned JSON format, and import it into the target project. The input uses `schemaVersion: 1` with `run`, `cases`, and `results`.

```sh
tack --workspace /path/to/project qa import /path/to/tack-qa.json
# To keep eligible screenshots with the run, use this on the first import.
tack --workspace /path/to/project qa import /path/to/tack-qa.json --evidence-root /path/to/project
tack --workspace /path/to/project qa runs
tack --workspace /path/to/project qa report RUN_ID --detail
```

Run imports and ticket creation or completion are separate actions. Reimport the same contents under the same `runId` to keep the existing counts. Different contents under an existing run ID produce a conflict. Each run retains the case version and expectations used at the time.

In the summary, click a count in the area and verdict grid to open matching results. Filter by API, browser, or visual checks and by mock or real data. The detail report keeps expectations, failure points, skips, retries, and evidence together. Use `review_pending` for visual results based only on screenshots or model observations.

Set `area` on a case when you know its classification. For an imported case, classify the exact case ID and version from the run. Cases without an area appear under **Unclassified (미분류)**.

```sh
# classifications.json: [{"caseId":"settings.notifications.save","caseVersion":"1","area":"Settings"}]
tack qa classify RUN_ID classifications.json
tack qa report RUN_ID --detail --area 'Settings' --status passed
```

Review screenshots for credentials and personal information before importing. With `--evidence-root`, Tack stores eligible PNG, JPEG, and WebP screenshots from that directory in the project database. Limits are 5 MiB per image and 128 MiB per import. Other screenshots and traces are shown as references.

## Execution history

The execution history view reads goals, role runs, and session runs saved by earlier versions. It shows the recorded state, linked tickets, and available evidence.

The view and `tack usage --full` show collected input tokens, cached input tokens, output tokens, and duration. Missing measurements appear as uncollected. Cached input is part of the input token total.

## Projects and data

Project data lives under `~/.local/share/agent-work` by default. The global installer stores runtime releases in `~/.local/lib/tack/releases/`. Keep durable product requirements, API contracts, and design documents in their source repositories.

To share tickets and sessions between checkouts, link the new checkout to the existing project ID. The checkout used to start the dashboard determines the evidence and Git worktree context for its starting project.

```sh
tack projects
tack --workspace /path/to/new-checkout init --link EXISTING_PROJECT_UUID
tack --workspace /path/to/new-checkout project show
tack --workspace /path/to/new-checkout dashboard --port 8788
```

Open **Worktrees (워크트리)** next to the project picker to inspect branches, uncommitted changes, unpushed commits, and recent activity. Removal is an explicit action with a confirmation and a check for local changes and running sessions.

`tack backup` makes a SQLite backup of the current project. Archiving a project keeps its records in read-only mode. Restore it from Projects to edit again. Permanent deletion requires separate confirmation and removes the selected project's Tack records.

## Updates

```sh
tack update
```

Update the global installation and restart the dashboard to load the new runtime. Tack keeps using the existing project IDs and databases. To upgrade from an older version, run the updater from the current release.

```sh
npx --yes github:Linternas/tack update

# From a local checkout that has the new source
node bin/tack.cjs update --source .
```

During migration, Tack backs up and disables the earlier managed project runners. The updater reports running work and custom runners so you can review them separately.

## Development checks

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
AGENT_WORK_JSDOM_ROOT=/path/to/project-with-jest-environment-jsdom node --test tests/*.cjs
```

Some Python tests bind to a local loopback port. Set the DOM test path to a project with `jest-environment-jsdom` installed.
