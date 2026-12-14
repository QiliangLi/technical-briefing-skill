# Place each topic illustration inside its topic block

- Status: implemented
- Created: 2026-12-14
- Last updated: 2026-12-14

## Problem and evidence

The maintainer reported on 2026-12-14 that readers take a topic image for an image of the item or topic above it and read it as a misplaced picture. The cause is the `before_topic` slot introduced by the 2026-09-18 topic-scoped illustration design, which assumed an image directly above a header is attributed to that header.

Measured on the sent issue `2026-12-14` (run `2026-12-11-070244`, 6 generated images):

- Every `tr[data-reader-role="explanatory-illustration"]` is the previous sibling of its topic header row, so the image is the last thing a reader sees in the previous topic. The `memory_dsa` image follows the `tpn` "更多相关进展" appendix box, and the first image of the issue follows the "本期判断" block.
- Spacing is inverted. Previous row bottom padding (10-12px) plus the image row top padding (8px) puts the image 18-20px from the previous topic, while the image row bottom padding (18px) plus the header row top padding (18px) keeps it 36px from its own header.
- The image frame uses the deep-card border (`1px solid #d2d2cc`) and the caption label is only "读图", so nothing in the frame names it as a topic figure.
- The topic navigation links to `#topic-<id>` in the header row, which scrolls the image out of view above the header.

The reader sees the header's 2px blue underline as the start of a topic. Anything above that line belongs to the previous topic.

## Goals and non-goals

Goals:

- A reader meets a topic image as the figure of the topic it explains.
- Keep every existing selection, binding, persona, QA, and asset-publication rule. The change is rendering only and adds no Agent work and no image generation.
- Keep `email.html` and `issue/issue.json` byte-identical.

Non-goals:

- No per-item or inline placement and no change to item cards.
- No caption-to-item anchor links and no marker on bound cards (maintainer decision, 2026-12-14).
- No re-layout of archived issues.

## Constraints and invariants

- Illustration may only add rows to the illustrated variant. The baseline and the immutable IssueDocument are untouched, so `templates/email.html` does not change.
- At most one generated image per topic, bound to 1-4 items of that topic, with `persona_used=true` and immutable published URLs. The task gates are unchanged.
- Illustration rows are never adjacent (`publication_manifest.illustration_provenance_errors`). With the image inside the topic block, a header row always separates two images, so the guard keeps holding.
- `advance` and resume stay idempotent: re-rendering yields the same output, and this change must not reset an already applied illustration task of an unsent run.
- Archived originals and manifests are never re-interpreted.

## Proposed design

### Renderer

`render_illustrated_html` inserts each topic image with the existing `after` mode of `_insert_in_slot`, immediately after the topic header row (the `<tr>` that contains `a#topic-<id>`) and before the topic's first card row. `data-illustration-slot` becomes `after_topic_header:<topic_id>`.

The illustration row uses `padding: 6px 28px 18px`. The header keeps `padding: 18px 28px 6px`, so the frame sits 12px below its header underline and 18px above the first card row, while the previous topic ends 28-30px above the header.

The frame gains `border-left: 3px solid #002fa7`, the header's own blue, so it reads as part of the topic block and no longer as one more white card. The caption row, the image size, and every other style stay as they are.

### Manifest vocabulary

`schemas/illustrated-publication.schema.json` accepts `placement` = `after_topic_header` (current) or `before_topic` (legacy). The prompt tells the Agent to emit `after_topic_header`. The renderer does not read `placement`, because layout is Python-owned, so a legacy manifest renders in the new layout unchanged. `illustrated_publication_validation_errors` keeps enforcing topic existence, the per-topic cap, and same-topic binding.

### Task identity

`constraints.layout_policy` is an instruction about Python behavior and does not affect the manifest. `prepare_illustrations` now compares an existing task input with the freshly built one through `_same_illustration_input`, which ignores the task-binding key and `constraints.layout_policy`. Rewording the note therefore no longer recreates an applied task, regresses the stage to `AWAITING_ILLUSTRATIONS`, and forces image regeneration.

## Compatibility and migration

- Archived issues: untouched. `original/email-illustrated.html` keeps the layout that was sent, and archive projections only rewrite prose.
- Stored manifests with `placement: before_topic` (every run before this change, including `2026-12-11-070244`) still validate against the schema and render in the new layout if their run is ever re-rendered.
- In-flight runs: none at implementation time, the latest run is `SENT`. An unsent run whose illustration task was applied under the old note keeps its task and images through the layout-insensitive comparison.
- No database migration, cache invalidation, or task-envelope change. The new note text changes the stored input digest for tasks created from now on, which is the normal new-run behavior.

## Failure, recovery, and rollback

- A missing topic anchor still skips the image, and final provenance validation fails because manifest and DOM no longer match (unchanged fail-closed path).
- An Agent that emits the legacy value is accepted. Any other value is rejected by the schema as before.
- Rollback is reverting the commit. Archives are unaffected because their manifests are not re-validated. An unsent run whose manifest was written with `after_topic_header` would need its illustration task recreated under the old schema, which means regenerating its images.

## Verification

- `tests/test_illustrated_publication.py` (20 passed): each image follows its topic header and precedes the first card row, for both placement values; slot name; frame carries the blue left rule and no anchor links; every non-illustration row keeps its baseline markup; schema accepts both values and rejects others; `_same_illustration_input` ignores the layout note and the binding key but not issue content; `prepare_illustrations` keeps an applied task whose stored binding digest was computed under the retired note, and still reopens it when an issue item changes. The last test fails under the previous digest comparison, which confirms it guards the regression.
- `tests/test_deterministic_publication.py`: the non-adjacency guard holds in the realistic layout, with the header row as the previous sibling.
- Narrow suites (`test_illustrated_publication`, `test_deterministic_publication`, `test_publication_manifest_roundtrip`, `test_stage_consolidation`, `test_agently_transport`): 44 passed.
- Full suite: 777 passed, 4 failed. The four failures are knowledge tests (`test_graph_surfaces` ×2, `test_knowledge_graph`, `test_knowledge_materialization`) that read `knowledge/`. The same four fail on committed `HEAD` code with the then in-progress `knowledge/` directory, and `test_committed_repo_builds_in_memory_and_matches_the_published_graph` fails on a clean `HEAD` checkout as well, so none is caused by this change.
- `python -m compileall -q briefing_skill scripts tests` and the Skill validator for the `SKILL.md` edit pass; `git diff --check` is clean.
- CI-style smoke in an isolated copy of the working tree: `demo --run layout-demo` reaches `READY_TO_SEND` with the illustration task `APPLIED` (`fallback_to_text`), `validate` reports 0 warnings and 0 failures, and the illustrated HTML equals the baseline when there are no images.
- Visual check on the sent `2026-12-14` issue, rendered from the archived baseline and the run's legacy manifest: 45 baseline rows plus 6 illustration rows, each image directly below its topic header, 0 misplaced; desktop and 390px mobile screenshots reviewed.

## Documentation impact

- `docs/contracts/illustrated-publication.md`: placement, frame, placement vocabulary, task identity.
- `SKILL.md`: visual rules paragraph.
- `prompts/illustrated-publication.md`, `schemas/illustrated-publication.schema.json`, and the `tasks.py` gate docstring.
- `docs/README.md`: this design is listed under History.

## Decision log

- 2026-12-14 — Maintainer report: the image above the topic header is read as an image of the item above. Direction accepted: move the image below the topic header. Alternatives considered and dropped: keeping the image above the header with a "next topic" label (the reader still meets topic N+1's figure inside topic N, and the first image would still follow the judgements), and placing it between card rows (a full-width figure between two-column cards raises "left card or right card" and shrinks to about 327px if put inside a card).
- 2026-12-14 — Maintainer decisions on the accompanying options: add the frame distinction; do not add caption-to-item anchor links; do not mark bound cards.
- 2026-12-14 — Implementation decisions: keep `before_topic` accepted so stored manifests stay valid; do not add a final-artifact placement check to `illustration_provenance_errors`, because a legacy manifest re-rendered in the new layout would mismatch it; exclude the layout note from the task staleness comparison instead of accepting task recreation at the run boundary, because this change does not alter what the Agent produces.
- 2026-12-14 — Implemented; durable rules absorbed into `SKILL.md` and `docs/contracts/illustrated-publication.md`, design moved to `docs/history/designs/`.
