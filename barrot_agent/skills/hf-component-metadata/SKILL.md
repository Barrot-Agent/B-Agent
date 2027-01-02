# SKILL: hf-component-metadata

**Name:** hf-component-metadata
**Version:** 1.0.0
**Status:** draft

## Description

Read the declared metadata of a **pinned, hash-verified** Hugging Face component
snapshot that is already on local disk: config facts, tokenizer facts, model-card
front matter, and the claims the card makes about the model.

Scope is extraction. It does not evaluate a model, measure a capability, or
establish that a publisher's claim is true. Every claim is returned as a
hypothesis with `capability_evidence: UNMEASURED`.

## Activation

- A task needs architecture facts (context window, vocab size, layer count,
  parameter footprint, architecture family) for a model already pulled locally.
- A task needs tokenizer facts (class, max length, pad/eos token, chat template).
- A task needs the claims a model card makes, with quotes, before deciding
  whether replication is worth attempting.
- Before any statement about what a model *is*, as distinct from what it *does*.

## Exclusion

- Do **not** use to measure, benchmark, or rank capability. Extraction is not
  evaluation; `capability_evidence` is fixed at `UNMEASURED`.
- Do **not** use to download. Pulling is a separate, network-touching step
  (`scripts/hf_re_handoff.py pull`); this skill reads what is already verified.
- Do **not** use on an unverified directory. A snapshot without a manifest and
  sidecar is not a snapshot; the skill refuses.
- Do **not** treat a model-card number as a reproduced result. TRACE-5 grade E
  (existence) at best, never Q.

## Required inputs

- `component_dir`: a directory containing `barrot_manifest.json` and
  `barrot_manifest.sha256`.
- Optional `prose_parser(text, repo_id) -> (claims, unparsed)` when the domain
  needs claim wording the default mathematics parser does not produce.

## Procedure

1. Import `barrot_agent.research.hf_component_metadata` (no `huggingface_hub`
   import; works offline and on a base install).
2. Call `extract_component_metadata(component_dir, prose_parser=...)`.
3. The manifest sidecar is checked first; then every recorded file's size and
   SHA-256; then any recorded path escaping the snapshot is rejected.
4. On success, read `config_facts`, `tokenizer_facts`, `card_facts`, `claims`.
5. Report `files_verified/files_recorded`, the revision, and the licence
   verbatim. Report `warnings` — they carry real disagreements (for example a
   config context window that disagrees with the tokenizer's max length).

## Outputs

A plain dict: identity (`repo_id`, `revision`, `license`, `manifest_sha256`,
`retrieved_at`, `source_id`), facts (`config_facts`, `tokenizer_facts`,
`card_facts`), `claims`, `claim_count`, `files_recorded`, `files_verified`,
`warnings`, and the fixed boundaries `capability_evidence="UNMEASURED"`,
`model_executed=False`, `network_used=False`.

`summarize(payload)` renders one line for logs and reports.

## Failure handling

- `ComponentIntegrityError` → **stop**. Do not read the facts anyway, do not
  reconstruct the manifest, do not "fix" a hash. A tampered snapshot has no
  usable metadata.
- No `README.md` → a warning, not a failure; config and tokenizer facts stand.
- No claims found → a warning. Zero claims is a **negative result** and must be
  reported as zero, never filled in from the model name or the publisher's
  marketing.

## Security

- Read-only: never writes to the snapshot, never writes a manifest.
- No network access and no model execution; weights are never loaded.
- No credential is read, logged, or passed; a private repo still requires a
  verified local pull first.
- Licence is reported verbatim and is not interpreted as permission to use.

## Tests

- `tests/test_01.md` — real extraction against a pulled snapshot, recorded run.
- `tests/test_hf_component_metadata.py` — synthetic snapshots: facts, claim
  attribution, tampered file, tampered manifest, path escape, custom parser,
  ordering, summary, and offline import without `huggingface_hub`.

## Limitations

- Claim extraction for HTML-table model cards needs a domain parser; the default
  parser handles markdown tables and mathematics prose. Verified: a card whose
  results live in a two-row grouped HTML table yields zero claims with the
  default parser.
- Facts describe the pinned bytes only, never behaviour.
- A `config.json` value can disagree with `tokenizer_config.json`; both are
  reported and the disagreement is preserved rather than reconciled.
