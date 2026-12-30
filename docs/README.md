# Documentation

This directory separates current documentation from dated project records. Start with `../README.md` for setup and `../SKILL.md` for Agent execution.

## Current architecture

- [Architecture](architecture.md) explains the pipeline, state boundaries, evidence boundary, and publication flow.

## Active designs

- [Design document rules and template](designs/README.md)
- [Roadmap, Idea Bank, and Evidence model redesign](designs/2026-08-29-roadmap-idea-bank-evidence-model-redesign.md)
- [Roadmap, Idea Bank, and Evidence Workbench blueprint](designs/2026-08-29-roadmap-idea-bank-evidence-workbench-blueprint.md)
- [Technical intelligence workbench UI screen content brief](designs/2026-08-30-technical-intelligence-ui-screen-content-brief.md)
- [Technical intelligence workbench UI style brief pack](designs/2026-08-30-technical-intelligence-ui-style-brief-pack.md)
- [Evidence Graph UI generation brief](designs/2026-08-31-evidence-graph-ui-generation-brief.md)
- [arXiv outage web fallback](designs/2026-09-24-arxiv-outage-web-fallback.md)
- [ZCode workflow orchestration for briefing runs](designs/2026-10-15-zcode-workflow-orchestration.md)
- [Feishu group assistant: lessons from PandaWiki and AstraBot](designs/2026-11-30-group-assistant-lessons-from-pandawiki-and-astrabot.md)

Create non-trivial designs under `designs/` before implementation. Once an implementation is complete, move durable behavior into the current architecture, operations, or contracts documentation. Historical design records belong under `history/designs/` only after that transfer is complete.

## Operations

- [Agently publication transport](operations/agently-publication-transport.md)
- [AI HOT invisible upstream](operations/aihot-invisible-upstream.md)
- [Execution telemetry](operations/execution-telemetry.md)
- [Historical backfill](operations/historical-backfill.md)
- [Knowledge freshness and publication gates](operations/knowledge-freshness.md)
- [Feishu group assistant](operations/group-assistant.md)
- [ZCode workflow run](operations/zcode-workflow-run.md)

These files describe how a current installation behaves and how to diagnose it.

## Contracts

- [Repository change governance](contracts/change-governance.md)
- [Code review invariants](contracts/code-review-invariants.md)
- [Editorial workbench UI](contracts/editorial-workbench-ui.md)
- [Archive reader](contracts/archive-reader-contract.md)
- [Human edit feedback](contracts/human-edit-feedback.md)
- [Illustrated publication](contracts/illustrated-publication.md)
- [Knowledge materialization](contracts/knowledge-materialization.md)
- [Project insight layer](contracts/project-insight-layer.md)
- [Semantic golden evaluation](contracts/semantic-golden-eval.md)
- [Technology value assessment](contracts/technology-value-assessment.md)
- [Feishu group assistant](contracts/group-assistant.md)

These files define durable interfaces and quality rules. Prompt and schema details remain in `../prompts/` and `../schemas/`.

## History

[History](history/README.md) contains old plans, release snapshots, reviews, conversations, and exploratory design notes. Files there explain how the repository evolved; they must not be used as the source of truth for current commands or defaults.

- [Implemented editorial workbench UI design](history/designs/2026-08-31-editorial-workbench-ui-implementation-spec.md)
- [Implemented Evidence Graph UI design](history/designs/2026-08-31-evidence-graph-ui-implementation-spec.md)
- [Implemented daily briefing knowledge graph design](history/designs/2026-09-01-daily-briefing-knowledge-graph-design.md)
- [Implemented GitHub Pages presentation, freshness, and analysis hardening](history/designs/2026-09-02-github-pages-presentation-and-freshness-hardening.md)
- [Implemented knowledge graph long-edge and lens differentiation diagnosis](history/designs/2026-09-02-knowledge-graph-lens-and-edge-diagnosis.md)
- [Implemented Idea continuous discovery and historical backfill](history/designs/2026-09-03-idea-discovery-and-backfill.md)
- [Implemented per-issue knowledge stage after send](history/designs/2026-10-26-knowledge-stage-after-send.md)
- [Implemented Feishu group assistant](history/designs/2026-11-27-feishu-group-assistant.md)
- [Implemented Feishu group assistant as a group member](history/designs/2026-11-28-group-assistant-as-group-member.md)
- [Implemented pinned radar reference date for re-dated issues](history/designs/2026-12-07-radar-reference-date-pin.md)
- [Implemented topic illustrations inside their topic block](history/designs/2026-12-14-illustration-inside-topic-block.md)
- [Implemented talk addressed to the Feishu group assistant](history/designs/2026-12-14-group-assistant-talk-addressed-to-the-assistant.md)
- [Implemented wordless messages and dated context for the Feishu group assistant](history/designs/2026-12-14-group-assistant-wordless-messages-and-dated-context.md)
- [Implemented where the Feishu group assistant places a contribution](history/designs/2026-12-15-group-assistant-contribution-placement.md)
- [Implemented where the Feishu group assistant's new-issue alert comes from](history/designs/2026-12-22-group-assistant-alert-sources.md)
- [Implemented the client-side hourly request budget for AI HOT collection](history/designs/2026-12-30-aihot-hourly-request-budget.md)
