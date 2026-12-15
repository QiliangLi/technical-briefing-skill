# Talk addressed to the Feishu group assistant

- Status: implemented
- Created: 2026-12-14
- Last updated: 2026-12-15

## Problem and evidence

The group-member design of 2026-11-28 keeps the assistant silent on small talk nobody addresses to it and answers a mention from the published corpus. It did not say what a mention that is itself talk gets, and the refinement had no way to answer one.

On 2026-12-14 the owner addressed the assistant in the official group with a playful summons of a few characters. Lexical retrieval had nothing confident, so the mention became a refinement. The session ran two searches (about 187k tokens, 4 min 09 s in total) and could end only in `none_relevant`; the program sent the one fixed sentence for that outcome and dropped what the session had written. The owner's reading: talk that is answered with a statement about the library does not sound like a member of the group.

## Goals and non-goals

Goals:

- A mention that is talk gets the short answer a member of the group would give.
- Talk costs no search: the session decides from what was said.
- What leaves the machine is still gated by the program.

Non-goals:

- Talk nobody addresses to the assistant stays silent.
- The fallback used when no session runs is unchanged: an expired refinement still sends the low-confidence answer after ten minutes.
- No deterministic detection of talk. The session judges, as everywhere else.
- Answers with citations and the `none_relevant` sentence for a real question the library cannot answer are unchanged.

## Constraints and invariants

- Apply is the only writer, and its semantic checks are final: an invalid output falls back and is never retried.
- Talk is the one reply the session writes whole, so it may carry nothing only the program may write: no link, no mention tag, no number that was not in what was said.
- A mention still gets at most one reply, of kind `answer`, through the outbox and its checks.

## Proposed design

- `schemas/assistant-refine.schema.json` gains an optional `talk` of 1 to 120 characters, and `queries` may be empty. A refinement ends in exactly one of a selection, `none_relevant`, or `talk`.
- `prompts/assistant-refine.md` has the session decide first whether the mention is talk or a question. For talk it runs no search and writes what a member of the group says back, in the language and register of what was said: one or two short sentences, no introduction, no promise of what it will do later, no fact from memory. A mention that opens with talk and carries a question is answered as a question.
- `Engine._refine_errors` adds `_talk_errors`: talk combined with a selection, `none_relevant` or a framing, talk with a link, a mention tag, or a number absent from the question.
- `Engine._apply_refine` sends talk as the answer and records the decision with reason `talk`. Since 2026-12-15 it types that answer into the chat as a new message, as a member would, unless the mention itself stood inside a thread. The outbox's door check for an answer therefore finds the message that asked through the answer's ID when the answer replies to nothing.

## Compatibility and migration

- Additive and optional: an output written without `talk` validates as before, and `schema_version` stays 1. Task inputs, the ledger and stored decisions do not change; a decision gains one more reason value.
- No migration. The resident process needs no restart, because `tasks apply` runs in its own process and reads the prompt, the schema and the engine from the working tree.

## Failure, recovery, and rollback

- Talk that breaks a rule makes the task invalid and falls back to the low-confidence answer, like any other invalid refinement.
- With no session running, talk still gets the fallback sentence; the runbook says so.
- Rollback is reverting the commit. A session still writing `talk` under the reverted schema has its output rejected, which is the same fallback.

## Verification

- `tests/test_assistant_source.py`: a talk mention answered with the session's text as an `answer` to the mentioning message, with the disposition `answered` / `talk`; talk refused when it carries a link, a mention tag, a number nobody said, or passes 120 characters; talk refused when combined with a selection, `none_relevant` or a framing. Six of these eight cases fail against the previous `engine.py`; the other two are refused by rules that already held.
- `assistant e2e` (offline replay of every assistant test): 174 passed.
- Full suite: no failure; the two touched test files also pass under `TZ=UTC`. `python -m compileall -q briefing_skill scripts tests` and `git diff --check` are clean.

## Documentation impact

- `docs/contracts/group-assistant.md`: the three outcomes of a refinement, the new refusals, what the session writes.
- `docs/operations/group-assistant.md`: talk addressed to the assistant, and the troubleshooting row for the fallback sentence.
- `prompts/assistant-refine.md`, `schemas/assistant-refine.schema.json`.
- `docs/README.md`: this design is listed under History.

## Decision log

- 2026-12-14 — Owner direction after the summons in the official group: small talk in the group stays unanswered, but when somebody addresses the assistant and it is talk, answering with a statement about the library feels wrong for a member of the group; it should answer as a member would.
- 2026-12-14 — Implementation decisions: the reply is written by the session, not chosen from fixed templates, so it can follow the register of what was said; talk runs no search; unaddressed talk and the no-session fallback are left as they are, the latter belonging to the open design review of 2026-11-30.
- 2026-12-14 — Implemented; durable rules absorbed into `docs/contracts/group-assistant.md` and `docs/operations/group-assistant.md`, design recorded under `docs/history/designs/`.
- 2026-12-15 — Owner: a reply need not always hang from a message; the answer to talk can simply be posted in the group. Answers to questions stay replies to the question, and so does talk asked inside a thread.
