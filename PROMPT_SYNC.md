# Prompt-runtime synchronization

Keep one `story_prompt_vX.Y.Z.txt` and one `summary_prompt_vX.Y.Z.txt` in
`prompts/`. Studio selects the newest numeric version of each family and
reports an error if its canonical schema block is incompatible.

The prompt filename identifies the authoring document. The embedded schemas
define the versions in ZIP metadata. Story v1.1.1 uses payload prompt version
1.0.0, while Summary v1.1.1 uses 1.1.1. Both use schema and contract version 1.0.0.

Stage 2 and Stage 3 builders require the original COMPLETE parent ZIP and a
separate POSTZIP receipt with the parent SHA-256, stage, payload prompt version
and POSTZIP PASS status. The receipt check binds these values to the parent
archive. Semantic and rights review require their own evidence.

## Upgrade procedure

1. Replace the active prompt file for each changed family.
2. Run `python scripts/verify_prompt_release.py`.
3. Run `pytest -q tests/contracts/test_prompt_library.py tests/contracts/test_summary_prompt.py tests/contracts/test_unified_release.py`.
4. Build the distributions and confirm that each includes only the two active prompts.

The default verifier checks the shipped prompt contracts and reports the reference
check as `NOT_EXECUTED`. To validate a specific Summary Stage 1 ZIP, including a
historical payload supported by the runtime, use:

```sh
python scripts/verify_prompt_release.py --summary-reference path/to/stage1.zip --summary-reference-sha256 EXPECTED_SHA256
```

Use the published checksum for the selected artifact in a reference-enabled job.
The default CI checkout runs prompt checks without external sample ZIPs. Reference
PASS verifies the local package contract and leaves production gates unverified.

Set `AI_STUDIO_PROMPTS_DIR` to load prompts from a different directory. The
Story prompt can also be selected explicitly with `AI_STUDIO_PROMPT_FILE`.
