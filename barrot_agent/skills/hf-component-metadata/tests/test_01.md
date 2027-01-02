# TEST 01 — hf-component-metadata

CASE: extract metadata from the pinned snapshot `ylfeng/ReF-Decompile` already
pulled into `.barrot/hf_re_components/ylfeng__ReF-Decompile`.
EXPECT: 8/8 files verified, manifest `c1dd708d33de…`, context 8192, 0 claims
with the default parser, `capability_evidence = UNMEASURED`.
PASS IF: every EXPECT value matches and no network or model execution occurs.

## Steps

1. `python3 -c "from barrot_agent.research.hf_component_metadata import extract_component_metadata, summarize; p = extract_component_metadata('.barrot/hf_re_components/ylfeng__ReF-Decompile'); print(summarize(p)); print(p['manifest_sha256'])"`
2. Compare each field against EXPECT.
3. Confirm `model_executed is False` and `network_used is False`.

## Result

Run: 2026-12-15

```
SUMMARY: ylfeng/ReF-Decompile@afbaa0c252b1 [mit] 8/8 files verified, 8192 ctx, 0 card claim(s), capability UNMEASURED
manifest_sha256: c1dd708d33ded428076f6198f812e1b7e9611ce97bd9ba3ce227eb363cb04aa6
files: 8 / 8
config_facts: {'model_type': 'llama', 'architectures': ['LlamaForCausalLM'], 'max_position_embeddings': 8192, 'vocab_size': 32256, 'hidden_size': 4096, 'num_hidden_layers': 32, 'num_attention_heads': 32, 'tie_word_embeddings': False, 'context_window_tokens': 8192, 'architecture_family': 'llamaforcausallm', 'weight_bytes_total': 13481025536, 'weight_shard_count': 3}
tokenizer_facts: {'tokenizer_class': 'LlamaTokenizerFast', 'chat_template_present': False, 'model_max_length': 16384, 'added_token_count': 0, 'pad_token': '<｜end▁of▁sentence｜>', 'eos_token': '<｜end▁of▁sentence｜>'}
claim_count: 0 | methods: []
capability_evidence: UNMEASURED | model_executed: False | network_used: False
warnings: ['ylfeng/ReF-Decompile: context disagreement config=8192 tokenizer=16384; ranking uses config', 'ylfeng/ReF-Decompile: no benchmark-table row or unambiguous prose claim naming this model was found']
```

VERDICT: 8/8 verified, revision `afbaa0c252b1`, manifest hash matches the
sidecar, `capability_evidence` = `UNMEASURED`, `model_executed` = `False`,
`network_used` = `False`.
EXPECTED: identical.
STATUS: **PASS**

Two observations recorded rather than smoothed over:

1. The card publishes its results in a two-row grouped HTML table, which the
   default mathematics parser does not read. `claim_count: 0` is the correct
   result for the default parser, not a silent success. The reverse-engineering
   profile supplies an HTML-table parser and yields 10 claims for the same file.
2. `config.json` says 8192 context; `tokenizer_config.json` says 16384. Both are
   reported and the disagreement is preserved as a warning. Extraction does not
   pick a winner.
