# Pin the radar reference date of a re-dated issue

- Status: implemented
- Created: 2026-12-07
- Last updated: 2026-12-07

## Problem and evidence

Radar freshness is measured from the active issue's `date_to`, interpreted as end of day in the configured timezone, and the release gate requires `issue/radar-direct.json`'s `reference_date` to equal that date in both `issue.json` and the database row (`docs/operations/aihot-invisible-upstream.md`). Every render re-selects the radar against that date.

Re-dating a finished issue before it is sent is an established operator action (2026-10-26 to 10-27, 10-31 to 11-02, 11-20 to 11-25). Those moves stayed inside the collected window, so the radar only swapped a few edge entries. Run `2026-11-27-070031` was collected through 2026-11-29 (latest source published 2026-11-26) and re-dated to 2026-12-07: `render --execute` removed all 16 radar rows, the section rendered only the "nothing found in the last 7 days" placeholder, and final validation still passed 16/0/0. The placeholder is misleading because those days were never collected, and the owner asked to keep both the new date and the already-selected radar.

## Goals and non-goals

Goals:

- Give an operator an explicit, auditable way to keep a finalized radar when the issue label date moves past the collected data.
- Have the release gate enforce it, so a pinned issue renders, resumes, validates and sends the same radar every time.

Non-goals:

- No change to default behavior: an issue without a pin keeps using `date_to`.
- No automatic inference of a collection cutoff from the data.
- No change to deep-item freshness, the legacy synthesis radar path, or what `date_to` means for the archive and knowledge stages.

## Constraints and invariants

- Radar freshness never falls back to the wall clock.
- A pin can only be earlier than or equal to `date_to`.
- `issue.json`, the database row and `radar-direct.json` must agree on the pin (three-way check).
- The same frozen run with the same reference date renders the same radar.
- Issues without a pin must keep byte-identical output.

## Proposed design

- A nullable `issues.radar_reference_date` column through an additive migration.
- `radar_direct.radar_reference_date(issue_data)` resolves the pinned date, else `date_to`. A missing date or a pin later than `date_to` raises.
- `normalized_radar_candidates` and the per-build reference record use the resolved date; the per-build cache stays keyed by run and is recomputed when the resolved date changes.
- Every issue-document builder spreads the pin into `issue.json` only when the row has one (`freshness.pinned_reference_date_field`), so the immutable document carries it across rebuilds.
- The release gate compares `radar-direct.reference_date` with the resolved date and requires the `issue.json` pin to equal the database pin. Its issue query selects the column.

Operator procedure when re-dating an issue past its collected data: update `date_from`/`date_to` and set `radar_reference_date` to the previous `date_to` on the `issues` row, add the same field to `issue.json`, then `render --execute` and `validate`. To let the radar follow the new date, leave the pin empty or clear it.

## Compatibility and migration

The column is additive and stays `NULL` on every existing issue, which resolves to the previous `date_to` behavior. Older sidecars without the field validate as before. No task, cache or envelope format changes.

## Failure, recovery, and rollback

- A pin later than `date_to`, or a missing date, fails the build with an explicit error.
- A disagreement between `issue.json`, the database and `radar-direct.json` fails the release gate instead of silently dropping the radar. The first real render caught exactly this when the gate's issue query did not yet select the column.
- Rollback is clearing the pin and re-rendering, which restores the re-selecting behavior.

## Verification

- `tests/test_radar_direct.py`: a pin keeps an older window; a pin later than `date_to` fails closed; the release gate accepts a consistent pin through its wired issue query and rejects an `issue.json` that lost the pin.
- Full suite: 772 passed.
- Run `2026-11-27-070031`, re-dated to 2026-12-07 with `radar_reference_date=2026-11-29`: final validation 16/0/0; the 16 radar rows match the pre-re-date snapshot in order, URL, category, title, summary and date; `email-illustrated.html` differs from the pre-re-date artifact only in the three date strings.

## Documentation impact

- `docs/operations/aihot-invisible-upstream.md`: reference-date rule, gate check and the re-dating procedure.
- `docs/contracts/code-review-invariants.md`: report-time invariant.
