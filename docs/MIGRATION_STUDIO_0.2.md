# Migrating Studio 0.1 to 0.2

Studio 0.2 keeps canonical Story, Summary and media schemas readable, but changes
how the desktop workflow interprets readiness, lineage and repair.

## Before upgrading

1. Keep every 0.1 package and checkpoint unchanged.
2. Install matching `ai-audio`, `ai-video` and Studio shell 0.2 distributions.
3. Open the parent directory in the unified Catalog and resolve broken lineage or
   stale artifact warnings before publishing.

## Package repair

The old UI could synchronize a manifest inside the selected source directory.
Studio 0.2 removes that path. Use **Migration & repair snapshot**, inspect the
`CREATE`, `MODIFY` and `REMOVE` dry-run, and choose a new destination outside the
source package. Publishing uses staging and succeeds only after exact file-set,
exact bytes and manifest checks pass.

Existing low-level repair functions remain importable for compatibility, but new
integrations should use `studio.package_snapshot.plan_package_snapshot()` and
`publish_package_snapshot()`.

## Readiness and audits

Readiness now uses `PASS`, `FAIL`, `PARTIAL`, `NOT_VERIFIED` and `STALE` across
both Studios. A package-level Summary delivery audit no longer verifies media by
itself: each media row must contain matching `path`, `sha256` and `status`.
Narration, subtitle and video duration parity is reported separately.

## Catalog and lineage

`studio_catalog.json` replaces separate UI catalog workflows. Summary-to-Story
projection links require exact `source_summary_sha256` evidence. Filename or
title similarity is never treated as lineage proof.

## Workflow presets

Choose one of `FICTION`, `NONFICTION`, `DOCUMENTARY`, `ADAPTED_SOURCE` or
`SUMMARY_ANALYSIS` before creating a draft. Presets apply schema-safe defaults to
new drafts and validate source/citation/grounding policy; they do not silently
rewrite an existing canonical artifact.

## Renderer imports

Callers should render whole workspaces through `studio.story_studio` and
`studio.summary_studio`. Package/media views now live in
`studio.summary_package_views`; Story draft projection UI lives in
`studio.story_projection_views`. The previous private wrapper names remain for
the 0.2 compatibility window.
