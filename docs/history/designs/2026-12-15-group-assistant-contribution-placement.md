# Where the Feishu group assistant places a contribution

- Status: implemented
- Created: 2026-12-15
- Last updated: 2026-12-15

## Problem and evidence

Every contribution was sent as a reply to the first message of the discussion it joined. A discussion held in a thread reads correctly that way. A discussion of standalone messages in the main channel does not: the reply opens a thread under a message its writer did not ask for, and to the group it looks as if the assistant had answered that one message. On 2026-12-14 the first message of such a discussion was an emoji, and a long reply appeared to answer it (see the design on wordless messages of the same day).

The owner's direction on 2026-12-15: a reply need not always hang from a message; when people are writing in the main channel, the assistant should write there too.

## Goals and non-goals

Goals:

- A contribution goes where the discussion was held: into a thread when people wrote in a thread, into the channel when people wrote standalone messages.
- The checks at the door are unchanged.

Non-goals:

- No change to where answers to mentions go, settled by the design on talk of 2026-12-14.
- No change to grouping, to which messages form a discussion, or to what the session writes.

## Constraints and invariants

- The platform refuses to reply to some message types, so in a thread the target stays the root when a person wrote it and otherwise the last message a person wrote there.
- A contribution is still one row of kind `recommendation`, gated by an accepted decision for its thread and by the mode being `auto`.
- A 👇 on a contribution silences its thread by the row's `thread_key`, which does not depend on the reply target.

## Proposed design

`Engine._reply_target` returns an empty target when no person wrote a reply inside the discussion, which is what a discussion of standalone messages is; the transport then posts a new message in the chat. Otherwise it returns what it returned before. `prompts/assistant-contribute.md` asks the session to make clear in `framing` what the reply answers, since the reply may stand in the channel rather than under the message.

## Compatibility and migration

- No schema or ledger change. An outbox row of kind `recommendation` with an empty `reply_to` means a contribution typed into the channel.
- Rows queued before this change keep their targets. No restart is needed, because the change is on the `tasks apply` side.

## Failure, recovery, and rollback

- A message posted in the channel that cannot be delivered is retried like any other row.
- Rollback is reverting the commit; nothing stored depends on the placement.

## Verification

- `tests/test_assistant_join.py`: a contribution to standalone messages is typed into the channel and a contribution to a thread is replied to in that thread; the notice, wordless-message and dislike cases follow the new placement; a discussion under another bot's message still goes to the last message a person wrote. The seven cases that pin the placement fail against the previous `engine.py`.
- `assistant e2e` (offline replay of every assistant test): 188 passed. Its live steps hold every discussion in a thread and keep their assertions.
- Full suite: no failure. `python -m compileall -q briefing_skill scripts tests` and `git diff --check` are clean.

## Documentation impact

- `docs/contracts/group-assistant.md`: where a contribution and a review go.
- `docs/operations/group-assistant.md`: the rule in plain words.
- `prompts/assistant-contribute.md`.
- `docs/README.md`: this design is listed under History.

## Decision log

- 2026-12-15 — Owner decisions on the two open questions: a contribution to messages written in the main channel is typed into the channel (change), and a mention keeps its second judgement as a discussion, because a gap the owner is told about privately comes from it (keep).
- 2026-12-15 — Implementation decision: "held in a thread" means that a person wrote a reply inside the discussion. A single standalone message is a discussion of the main channel and is answered there, which is what a member does.
- 2026-12-15 — Implemented; durable rules absorbed into `docs/contracts/group-assistant.md` and `docs/operations/group-assistant.md`, design recorded under `docs/history/designs/`.
