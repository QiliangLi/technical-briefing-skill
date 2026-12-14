# Illustrated Publication Contract

This document records the visual workflow that has already been validated on the committed `2026-08-09-193020-replay-pr27-33` briefing and is now the production contract.

## Two artifacts are mandatory

Every completed run publishes both files:

```text
workspace/runs/<run_id>/email.html
workspace/runs/<run_id>/email-illustrated.html
```

`email.html` is the text-first baseline. `email-illustrated.html` contains the same reader-facing briefing text plus explanatory illustrations. Illustration generation must never rewrite or re-rank the briefing.

If image generation is unavailable or every image fails QA, `email-illustrated.html` is still created and deterministically degrades to the baseline content. The second artifact is not optional; only the number of successfully generated images may fall to zero.

## Verified issue-level workflow

The factual/text issue is finalized and its baseline email is rendered before any issue-level illustration task starts. `issue/issue.json` is therefore an immutable publication input, and `email.html` is already available regardless of image-generation success:

```text
fact-checked issue + issue synthesis
  -> finalize immutable issue/issue.json
  -> render deterministic email.html baseline
  -> READY_FOR_RENDER
  -> illustrated_publication task (one pass per issue)
     -> read only the finalized IssueDocument
     -> load Ian style + Qiliang overlay/reference manifest
     -> verify all required persona anchor images exist
     -> choose at most one synthesizing image per topic (zero is allowed)
     -> bind every image to 1-4 items of the same topic
     -> every generated image includes the approved Qiliang Ian persona
     -> generate and QA images
     -> illustrations/manifest.json
  -> render email-illustrated.html from the exact baseline + manifest
  -> final reader validation on the actual send artifact
```

The important dependency rule is that illustration generation may delay the final enhanced publication artifact, but it can never delay or rewrite `issue/issue.json` or the baseline `email.html`. The run is promoted to final validation/send only after the illustration task has either produced a valid manifest or explicitly degraded to text.

The illustration task is recreated when its input no longer matches the finalized issue. `constraints.layout_policy` is excluded from that comparison: the note describes Python-owned rendering, and rewording it must not reopen an applied task on an unsent run.

Illustrations are topic-scoped. Each topic receives at most one image, and a topic may receive none; the total never exceeds the number of topics. The topic image must make the topic's key information intuitively understandable: it synthesizes the topic's high-score items (preferring items cited by the issue judgements) into one coherent mechanism picture rather than illustrating arbitrary concepts or collating unrelated motifs. Every generated image records `bound_item_ids` (1-4 items of the same topic), its caption names the covered items, and the renderer inserts it directly below that topic's header and above the topic's first card row, so a reader meets it as that topic's figure. The frame carries a 3px blue left rule that echoes the header; it adds no links, and the item cards stay unchanged. Python task validation enforces the per-topic cap, topic existence, and same-topic binding; an Agent manifest that violates them is rejected. `placement` is `after_topic_header`. The retired `before_topic` value stays accepted so that manifests written before 2026-12-14 remain valid, and the renderer does not read the value because layout is Python-owned. The Agent must still avoid decorative, redundant, or near-duplicate images.

## Sole AI illustration style

The briefing has one AI image-generation style/persona path:

```text
ian-xiaohei-illustrations
+ assets/persona/ian-qiliang/overlay.md
+ assets/persona/ian-qiliang/reference-manifest.yaml
```

The installed Ian Skill owns the visual DNA, composition patterns, prompt structure, and image QA. The project overlay replaces only Ian's recurring “小黑” character with Qiliang. The reference manifest is the only persona-reference owner.

Required anchors:

- `identity_anchor`: stable identity/face/hair/glasses/clothing reference;
- `action_anchor`: full-body action and scale reference;
- `wide_scene_anchor`: horizontal scene density and persona-participation reference.

All three paths are validated by the runtime before the `illustrated_publication` task is created, and CI asserts that the committed files exist. A missing reference is never permission to silently generate a generic character or switch styles.

**Guizang is not an AI image-generation style in the current pipeline.** Guizang-derived card/HTML presentation remains unchanged and may host the final images, but Guizang Material Illustration, the old Guizang persona definition, and `assets/persona/reference.jpg` are retired from image generation.

## Host-specific image generation

The publication contract is host-independent; only the image-generation transport differs. Since 2026-10 the default transport is the API-direct path below; the Codex paths remain supported alternatives when the API is unavailable.

### API-direct host path (default)

The executor generates images by calling the configured OpenAI-compatible image-generation API directly through `briefing_skill/image_api.py`:

1. `config/settings.yaml` `image_api` owns the endpoint list (tried in order), model, size, quality, timeout, and retries. Endpoints without a configured entry fall back to the built-in default list.
2. The API key lives only in the git-ignored `workspace/secrets/image_api.json` (`{"api_key": "..."}`) or the `BRIEFING_IMAGE_API_KEY` environment variable. It is never committed, logged, or copied into task outputs.
3. Prompts are still built from the Ian Skill style DNA plus the Qiliang persona overlay. When persona-consistency references are supplied the client calls `/images/edits` with the reference-manifest anchor images; without references it calls `/images/generations`.
4. The executor (host Agent) runs `python -m briefing_skill.image_api --prompt-file <p> --out <png> [--ref <anchor.png> ...]` per image, then performs the same persona/label/fact QA as the Codex paths and records `qa_notes` stating the `api_direct` generation path.
5. Selection policy, per-topic caps, `bound_item_ids`, captions, asset publication (commit-SHA raw URL plus release backup), and `fallback_to_text` semantics are identical to the Codex paths. The API path replaces only the image-generation transport, never the style/persona contract or the manifest schema.

A real API failure (every endpoint and retry exhausted, missing key file) degrades exactly like a Codex generation failure: skip that topic's image or fall back to text; never fabricate a manifest entry.

## Personal IP

The personal visual identity is the Qiliang project override defined by:

```text
assets/persona/ian-qiliang/overlay.md
assets/persona/ian-qiliang/reference-manifest.yaml
```

For every AI-generated explanatory illustration:

- the approved Qiliang persona must appear;
- the character is normally about 15-25% of the canvas and remains secondary to the technical mechanism;
- the character physically performs the core conceptual action rather than merely watching the diagram or decorating a corner;
- role and placement may vary across images while identity remains stable;
- no chibi/cute styling, exaggerated presenter poses, signatures, author labels, generic replacement character, or evidence occlusion;
- do not merge in the retired Guizang white-shirt/blue-tie persona description.

Mandatory IP presence is a visual-identity invariant, not a requirement for the character to dominate the composition.

## What is no longer the production workflow

The older per-item design (`visual_routing` -> seven visual modes -> per-item `illustration_brief`) was a broader architecture sketch and was not the path used by the validated illustrated briefing. The active runtime supersedes that execution path with the single issue-level `illustrated_publication` stage.

If an archived compatibility task still invokes those old prompts, they are also required to use the Ian/Qiliang image contract. The mode names may remain for resume compatibility, but no legacy task may re-enable Guizang image generation.

## Failure semantics

Image failure is never a briefing-content failure:

- the immutable `issue/issue.json` and baseline `email.html` are already complete before image generation starts;
- missing or failed image entries are skipped;
- a generated image that does not include the required Qiliang persona is not admitted to the illustrated artifact;
- missing Ian/Qiliang reference anchors fail closed to the image path rather than changing identity/style;
- on Claude Code, failure means the Codex bridge/task actually failed, not merely that Claude lacks native image generation;
- `email-illustrated.html` is still produced;
- final validation continues to check the actual send artifact;
- exact factual text remains owned by the fact-checked briefing, not by the image model.

The default send artifact is the illustrated HTML because it is the final publication variant. Local generated images are converted to CID parts by the existing email send path; remote image URLs remain remote.

### Codex host

When the whole Skill is running in Codex, the Agent uses the current Codex image-generation capability directly. There is no delegation hop and no special setup in the briefing workflow.

### Claude Code host

The Claude Code models used for this workflow currently do not provide native image generation. That must **not** be interpreted as `image generation unavailable`.

The expected Claude Code setup already has [`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc) installed. For `illustrated_publication`, Claude Code must:

1. invoke the plugin's `codex:codex-rescue` **subagent** through the Claude Code `Agent` tool;
2. delegate the entire current issue-level illustration task in one fresh foreground run (`--fresh --wait`), not one Codex task per image;
3. forward the same task input, Prompt, Schema/result binding, Ian/Qiliang persona references, output directory and expected result path;
4. let Codex generate and QA all selected images in the same repository checkout and write the Schema-valid task result JSON itself;
5. verify the produced task JSON/assets and then continue the ordinary `advance` flow.

`codex:codex-rescue` is a subagent, not a Skill. Do not call `Skill(codex:codex-rescue)` and do not recursively wrap `/codex:rescue` inside another Skill. The plugin's rescue runtime is write-capable and uses the same local Codex installation/authentication and repository checkout.

The reason for using a single foreground delegated task is important: image count remains content-driven, but delegation count does not scale with image count. The factual IssueDocument and baseline email are already complete before delegation starts; only the enhanced publication artifact waits for the image-capable task.

Only a genuine bridge failure (plugin unavailable, Codex unauthenticated, delegated run failure, Ian/Qiliang reference failure, or image QA failure) may trigger `fallback_to_text` on Claude Code. The absence of native Claude image generation by itself is never a fallback condition.
