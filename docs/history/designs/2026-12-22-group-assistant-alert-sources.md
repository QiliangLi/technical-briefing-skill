# Where the Feishu group assistant's new-issue alert comes from

- Status: implemented
- Created: 2026-12-22
- Last updated: 2026-12-22

## Problem and evidence

The alert that offers a new issue to the group had one source: the group's discussions, and every pick had to quote a message of the group. While nobody spoke, the discussions did not change, so every alert was tied to the same message. In the official group the only question ever asked was one about decode offloading, and the five alerts of 2026-12-09, 12-14, 12-15, 12-17 and 12-19 were all about it. The runbook spoke of the last fourteen days; the code had no time bound, so the source never expired.

The owner's direction on 2026-12-21 and 12-22: an issue is offered even when nobody speaks; but when there is no new topic, later alerts must not keep recommending what relates to the old one; and the ideas the briefing records can be thrown to the group for review.

## Goals and non-goals

Goals:

- Every issue is offered to the group.
- A discussion ties picks to the group only while it is new: a quiet group is not told about one old topic issue after issue.
- With nothing new to tie to, picks come from the issue along the briefing's own topics, and change from issue to issue.
- Ideas first recorded in an issue can be offered to the group for review.

Non-goals:

- No interest profile from reactions yet; reactions on an alert are recorded as before and may feed a later design.
- The weekly Idea cards with their four buttons are unchanged and still need a confirmed push.
- No change to how a discussion is looked at or to what a contribution says.

## Constraints and invariants

- Apply is the only writer, and what leaves the machine is gated by the program.
- The alert goes to the first whitelisted group and is tied only to that group's own messages.
- A document told to the group before is never told again.
- Everything shown about a document is its own published text; the session writes one sentence per pick.

## Proposed design

- `Engine._alert_payload` writes input format 3. `discussions` holds what people wrote in the first whitelisted group since the previous alert was queued, or from the last fourteen days before the first one. `items`, `judgements` and `ideas` carry each document's topic, the configured name of it, and what it means for the team's work; an idea also carries its plain copy where one was written. `covered_topics` holds the topics of the last two alerts (`ALERT_RECENT_COVERAGE`) and `already_told` what earlier alerts cited. `directions` lists every configured topic with its name, whether its file lists topics under `topics` or holds one under `topic`.
- A pick has a `source`. `discussion` quotes a message of `discussions`. `direction` names the document's own `topic` and quotes nothing. A judgement carries no topic, so only a message brings it in.
- `Engine._alert_errors` refuses a document outside the issue, one told before, a topic that is not the document's own, a second pick on one topic, and a topic one of the last two alerts covered. The numbers of a pick by topic must come from the document.
- `Engine.queue_alert` always queues a task. `Engine.refresh_alerts`, run when the process starts, rebuilds a waiting alert written in an older format, keeping its ID and deadline.
- `compose_alert` labels a pick by topic with its topic, heads the message by what it is tied to, and ends with an invitation to react when it offers an idea.

## Compatibility and migration

- Additive for the ledger: no new table or column. An alert decision already records the documents it cited.
- A pick without `source` is a pick tied to a discussion, so an output written for the earlier prompt validates as before against a current input.
- An alert waiting from the earlier format is rebuilt at the next start of the process.

## Failure, recovery, and rollback

- A refused pick makes the task invalid and the issue silent for that group, as before.
- Rollback is reverting the commit and restarting the process. A pick with `source` `direction` then fails the earlier schema and the issue stays silent.

## Verification

- `tests/test_assistant_join.py`: an issue is offered to a group that has discussed nothing, with the new ideas and no discussion; a later issue with nothing new said carries no discussion and a pick quoting the old message is refused, while a message written after the previous alert is carried; a pick by topic is labelled with the topic and an idea makes the message invite a verdict; a mixed alert labels only the pick by topic; the door refuses a document told before, a second pick on one topic, a topic one of the last two alerts covered, a topic that is not the document's own, and a number absent from the document. The topics of the last two alerts are left alone, the alert before the previous one counting too; a topic file that holds one topic is read like one that lists several. Six of the nine alert cases first written fail against the previous code; the other three pin what must not change.
- `tests/test_assistant_service.py`: an issue is offered once to a quiet group and the next one carries what was said in between; a waiting alert from an older format is rebuilt when the process starts, keeping its ID.
- `assistant e2e` (offline replay of every assistant test): 196 passed; the two files also pass under `TZ=UTC`. `python -m compileall -q briefing_skill scripts tests` and `git diff --check` are clean.

## Documentation impact

- `docs/contracts/group-assistant.md`: when an alert is queued, what its input holds, the new refusals, where an alert goes and what ties it to the group.
- `docs/operations/group-assistant.md`: the rule in plain words, and a troubleshooting row.
- `prompts/assistant-alert.md`, `schemas/assistant-alert.schema.json`.
- `docs/README.md`: this design is listed under History.

## Decision log

- 2026-12-21 — Owner: as long as nobody speaks, the source of the recommendations is always the same; think about how to improve it. Held the alert queued that evening rather than send a sixth on the same topic.
- 2026-12-22 — Owner decisions: an issue is offered even when nobody speaks (change from the proposal's alternative of staying silent); when there is no new topic, later alerts must not keep recommending what relates to the old one; ideas can be thrown to the group for review. The proposal's second layer, questions left open for thirty days, was dropped: an old question is an old topic.
- 2026-12-22 — Implementation decisions: "new" means written since the previous alert was queued, with no bookkeeping per thread; rotation is enforced on topics, the previous alert's topics being excluded, since that is what the owner can see change from issue to issue; an idea is offered inside the alert rather than by the weekly cards, whose push still needs the owner's confirmation.
- 2026-12-22 — Implemented; durable rules absorbed into `docs/contracts/group-assistant.md` and `docs/operations/group-assistant.md`, design recorded under `docs/history/designs/`.
- 2026-12-22 — Found while the first alert under these rules was waiting: the subject the group had been told about for five alerts spans three topics (状态感知网络, KVCache管理, AI芯片与加速器), so leaving out the previous alert's topics alone let it back through another of the three; rotation now leaves alone the topics of the last two alerts. Four configured topics live in files that hold one topic each and were not being read, so their names did not resolve and they were missing from the group's directions; `load_topics` reads both shapes. A judgement carries no topic, so the prompt no longer offers it as a pick by topic. The input format is raised to 3 so that an alert waiting since the first version is rebuilt by the next start of the process instead of being judged on the narrower coverage.
- 2026-12-22 — The first alert under these rules went out at 09:35 for the issue of 2026-12-21: two ideas and one item on 边界探索, Agent语义加速 and DPU随路卸载, none on the old subject. Its two idea sentences restated the claim that the idea's own line already carries, so the prompt now asks for what the group could judge and not for a restatement of what is printed below.
- 2026-12-24 — The next alert (issue of 2026-12-23) came out as three ideas, each introduced by a label such as 「评审焦点：」 rather than by a sentence: told not to restate what is printed, the session had nothing plain left to say. The prompt now asks for plain words first, forbids a label as the opener, and takes at most two ideas so that an item keeps its place.
- 2026-12-25 — Two colleagues asked in the group about AI-cluster congestion and flow control (one of them, with @, about three protocols the library does not hold). The alert for the issue of 2026-12-25 was the first tied to a live question: one pick along that message and two on topics never alerted. Its tied sentence opened with a remark on the pick (「正对群里问的…：」) and another sentence carried a claim from a neighbouring document, so the prompt now asks for what was asked as the subject of the sentence, and for the cited document's claims only.
