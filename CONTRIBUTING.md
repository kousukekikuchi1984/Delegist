# Contributing

Start with a fixture and a reproducible reason to change the public contract. Run the [local checks](docs/compatibility.md#verification) before submitting a change. Keep examples synthetic and scrub local paths, transcripts and keys. New backend versions need an actual upstream executable test with a mock peer. Paid smoke tests require separate authorization. Keep the dispatcher synchronous, bounded and independent of any host orchestrator.

For changes to the execution contract, run the [formal checks](formal/README.md) and use the invariant IDs to scope review. Lifecycle and process changes affect INV-001, INV-002, INV-006 and INV-007. Outcome changes affect INV-004 and INV-005. Receipt changes affect INV-002, INV-003 and INV-009. Permission changes affect INV-008. Changes to task verification affect INV-010. Documentation and cosmetic edits that leave these contracts intact need no model changes.

Licensing is pending owner approval. Do not publish packages or release binaries from this checkout.
