# Candidate model licence notes

No candidate model weights are included in Cardinal's source tree or APK. These notes record why
each candidate is not yet redistributed by Cardinal; they are not legal advice.

| Candidate | Upstream license | Redistribution status |
|---|---|---|
| QVAC BotPsy 0.8B GGUF files | Apache-2.0 | Potentially redistributable with notice, but not yet pinned or device-evaluated; app download only after catalog promotion |
| MiniCPM5 1B | Apache-2.0 | No official GGUF pinned; conversion provenance/licensing to verify before hosting |
| LFM2.5 1.2B Thinking | LFM Open License | Requires review of terms and attribution/use restrictions; not cleared for app download |
| FunctionGemma 270M IT | Gemma Terms of Use | Gated upstream; user must accept Google's terms directly. Cardinal will not bundle or bypass gating |
| RWKV7 Decision 2.9B | Apache-2.0 | Runtime not integrated; no chat-agent use in 1.0 |

Existing catalog models are downloaded from their upstream publishers and retain their upstream
licenses (see `for Android/THIRD_PARTY_NOTICES.md` and `for Android/mobile_model_catalog.py`).
User-imported GGUFs are the user's responsibility; the app validates file integrity but does not
grant license rights.
