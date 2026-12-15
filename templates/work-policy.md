## Unified task and session records

- Use global `tack` for substantive work. Start with `tack search "keywords"` and `tack resume TASK_ID` for a matching unfinished task. Reuse the ticket for the same outcome, including retries and reviews. Brief questions need no ticket.
- Bind the actual thread with `tack bind THREAD_ID TASK_ID`. Update only work you perform, verify or explicitly receive. Use the latest version for writes, and keep the task queue, blocker, next action and verification concise.
- Use task `queue` for the work state. Keep unresolved problems and QA in `issue` and `qa` during investigation or verification. In `waiting`, record the unblock condition in `next_action`. Mark actual API requests with `is_api_request` and confirmed UI routes with `page_path`, excluding credentials and secret query values.
- For confirmed intake sources, reuse project tags (`tack filter list`). Pin recurring filters as needed. See `handoff-state` for tagging.
- Reconcile owned work before handoff or final response. Keep `in_progress` only while work continues. Mark a task done only with scoped evidence and a resolution. Record session completion independently.
- Start from bounded CLI summaries. Read required acceptance, decisions and contracts, then fetch specific records when more context is needed. Use `handoff-state` for relations, follow-ups, checkpoint and recovery procedures, or a meaningful pause, completion or handoff.
- Keep plans, progress, QA, verification evidence and handoffs in Tack. Use records for long evidence and keep durable product, API and design documents in their source repository. Write standalone reports when explicitly asked. Keep secrets and full conversation logs out of Tack.
