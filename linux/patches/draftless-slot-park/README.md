# STRATA_SLOT_PARK_DRAFTLESS (opt-in)

With `--mtp` and `--batch N` but without `--batch-mtp`, an idle batch slot was overwritten without being parked
("slot N not parked before its overwrite (its X tokens have no per-slot draft K/V without --batch-mtp)"). The next
turn of that conversation then read its prompt again. With `STRATA_SLOT_PARK_DRAFTLESS=1` such a slot is parked as
a draftless image, which the conversation cache can already restore. The drafter's K/V is left as it was, so drafts
are poorer and tokens stay the same.

- Two cases are not parked this way. If a parked copy with draft K/V holds all but `STRATA_SLOT_PARK_DRAFTLESS_GAP`
  tokens (default 8192), the slot is left alone, so a short read keeps the drafter right. Beside `STRATA_SLOT_PARK`
  (layer split), the switch does nothing.
- Borrowing from a draftless donor (one GPU) restores it without the draft layer.
- 228 tree: upstream's `--conversation-spill-*` tier takes no draftless image. `STRATA_CONV_TIER_DIR` keeps the mark.
- The default path (env unset) is unchanged. An empty value counts as off.

Patches: `v0.2.12-l6/` (on g3-212-q50-l6 75c2f059, Galactica's production source) and `merge-228-l6b/` (on
merge-228-l6b fc599c2de, the RTX 5090's tree; apply with `git am --directory=engine` is NOT needed, the paths
already carry `engine/`).

Checked: both build on Linux (CUDA 13.0, sm_86). The 212 conversation and slot_chain tests pass (14/14). An
adversarial review of round 1 led to round 2. Not run on a GPU: Galactica's split runs STRATA_SLOT_PARK, where the
switch does nothing. A single-GPU box without `--batch-mtp` is needed to see it work: count `parked ... from slot N
(draftless)` and the remaining "no per-slot draft K/V" lines. A box with `--batch-mtp` (the 5090 today) does not
need it.
