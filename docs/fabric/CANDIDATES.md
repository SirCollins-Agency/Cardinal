# Candidate models (evaluation only)

These models were evaluated for possible later Cardinal catalog inclusion. **They are not bundled,
not downloaded automatically, and not selectable by the router.** A candidate becomes an
official catalog entry only after:

1. a pinned GGUF (or converted artifact) with recorded revision, filename, byte size and SHA-256;
2. a license review permitting redistribution or download through the app;
3. a physical-device memory/performance evaluation (including 3.5–4 GB RAM class phones);
4. runtime compatibility verification with the pinned llama.cpp (including chat template, tool
   calls and vision projectors when applicable).

The machine-readable manifest is [candidates.json](candidates.json); license notes are in
[LICENSES.md](LICENSES.md). Verification metadata reflects Hugging Face repository inspection on
2026-12-26 and is not a redistribution license.

| Model ID | Upstream repository | License | Status | Reason |
|---|---|---|---|---|
| `botpsy-0.8b-q4-k-m` | `qvac/BotPsy-0.8B-GGUFs` | Apache-2.0 | `evaluation-only` | GGUF repository verified; imatrix/projector and runtime compatibility not audited |
| `botpsy-0.8b-q8-0` | `qvac/BotPsy-0.8B-GGUFs` | Apache-2.0 | `evaluation-only` | Same repository; needs device benchmark before promotion |
| `minicpm5-1b` | `openbmb/MiniCPM5-1B` | Apache-2.0 | `conversion-required` | No official GGUF in the base repository at verification time; conversion recipe required |
| `lfm2.5-1.2b-thinking` | `LiquidAI/LFM2.5-1.2B-Thinking` | LFM Open License (review required) | `license-review-required` | Not Apache/MIT/Gemma-compatible by default; redistribution terms need review |
| `functiongemma-270m-it` | `google/functiongemma-270m-it` | Gemma Terms of Use | `gated-manual` | Upstream is gated/manual approval; not downloadable without user-accepted terms; third-party GGUFs are not official |
| `rwkv7-decision-2.9b-q5-k-m` | `RWKV-Agent-Lab/RWKV7-Decision-2.9B-GGUF` | Apache-2.0 | `runtime-not-integrated` | GGUF verified but it is a decision/classification head, not a chat agent; requires a separate runtime path |

## Existing catalog vs candidates

Cardinal ships no candidate weights. Users may choose to download the existing verified catalog models
(Qwen3/Qwen3.5, Gemma 4 E2B, EmbeddingGemma, SenseVoice) from their upstream publishers through the
app, or import any GGUF they already have after local validation. Importing a GGUF is a user action
and does not imply Cardinal endorses or redistributes it.
