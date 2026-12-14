# Wordless messages and dated context for the Feishu group assistant

- Status: implemented
- Created: 2026-12-14
- Last updated: 2026-12-14

## Problem and evidence

On the evening of 2026-12-14 a member of the official group sent one emoji. Eleven seconds later the process queued a look for the discussion that emoji had opened. The owner's next two standalone messages, a playful summons of the assistant and an ellipsis, arrived within the clustering gap and joined it. When the session ran the look it was shown the emoji, the summons and the ellipsis, plus the group's messages from before the discussion: one question about decode offloading, which the owner had written on 2026-12-07. Nearby messages carried no time and had no age limit, so a week-old question read as the matter at hand. The session read the summons and the ellipsis as a request to answer it, cited two documents, and the program posted the reply as an answer to the discussion's first message, the emoji.

The owner saw an emoji answered with a long reply about decode offloading.

Three things were wrong:

- A message with no words in it opened a discussion and named it.
- Context from before a discussion was undated and unbounded in age.
- Nothing told the session that a nearby message was not said in the discussion.

## Goals and non-goals

Goals:

- An emoji, a sticker or bare punctuation on its own never opens a discussion, wakes a look, extends one, or becomes the message a reply hangs from.
- The session can tell how old a nearby message is, and is not handed history as context.
- A mention is answered whatever else it holds.

Non-goals:

- Where a reply is placed inside a discussion (always its first message a person wrote) is unchanged.
- A mention still opens or joins a discussion like any other message with words.
- Non-text messages are not shown to the session as placeholders.

## Constraints and invariants

- Every message from a whitelisted chat is still kept in the ledger, with one disposition.
- The session judges what is worth saying; the program only decides what counts as a message that can be discussed, as it already did for system notices and other bots.
- Grouping rules for replies and for clusters of standalone messages with words are unchanged.

## Proposed design

- `events.carries_words` says whether a message holds a letter, a digit or a CJK character outside an emoji token such as `[看]` or `[OK]`.
- In `Engine.ingest`, a message from a person, in a group, that is not a mention and carries no words keeps its own thread key, touches no thread and is settled at once as `ignored` with the reason `no_words`. A wordless reply keeps its thread's key, so it stays readable in the thread's window, but bumps no activity and wakes no look.
- `Engine._discussion_key` skips such messages when it looks for the last standalone message a person wrote.
- `Engine._discussion_window` shows nearby messages with their `at` and only from the last day (`CONTEXT_MAX_AGE_SECONDS`).
- `prompts/assistant-contribute.md` says that `nearby` is context, not part of the discussion, and is to be quoted only when the discussion itself refers to it.

## Compatibility and migration

- No schema, ledger or task-envelope change. The disposition reason `no_words` is a new value.
- Messages ingested before this change keep their thread keys. A discussion already named by an emoji keeps its name for replies inside it; it is no longer extended, because new wordless messages do not join it and a new message with words no longer clusters under a wordless one only while the gap holds.
- The resident process must be restarted for the intake change; `tasks apply` does not.

## Failure, recovery, and rollback

- A message wrongly taken for wordless, such as a script the pattern does not cover, is kept in the ledger and costs nothing but a missed look; the pattern is one regular expression with a test table.
- Rollback is reverting the commit and restarting the process. Nearby messages without `at` remain valid input for the session.

## Verification

- `tests/test_assistant_join.py`: four wordless messages (an emoji token, punctuation, a pictograph, a bracketed Latin token) settle as `ignored` / `no_words`, queue no look, and are not joined by the next discussion, whose reply target is its own first message; four messages with words (digits, one character, words with an emoji, letters) still open one; an emoji that mentions the assistant is still answered; a wordless reply keeps its thread key; nearby context holds only messages from the last day and carries its time. Six of these eleven cases fail against the previous `engine.py`; the other five pin behavior that must not change.
- `assistant e2e` (offline replay of every assistant test): 185 passed.
- Full suite: no failure. `python -m compileall -q briefing_skill scripts tests` and `git diff --check` are clean.

## Documentation impact

- `docs/contracts/group-assistant.md`: what opens or extends a discussion, what a `contribute` input holds.
- `docs/operations/group-assistant.md`: the grouping rule in plain words, and a troubleshooting row.
- `prompts/assistant-contribute.md`.
- `docs/README.md`: this design is listed under History.

## Decision log

- 2026-12-14 — Owner report: a member sent one emoji and the assistant answered with a long reply about decode offloading; why did it answer at all. The reconstruction above is from the ledger and the task's input and output.
- 2026-12-14 — Implementation decisions: wordlessness is decided by the program, because it is a property of the message and not a judgement of worth, the same line already drawn for system notices and other bots; nearby context is bounded at one day and dated rather than removed, because a discussion often refers to what was said just before it; reply placement and whether a mention should open a discussion are left for the open design review of 2026-11-30.
- 2026-12-14 — Implemented; durable rules absorbed into `docs/contracts/group-assistant.md` and `docs/operations/group-assistant.md`, design recorded under `docs/history/designs/`.
