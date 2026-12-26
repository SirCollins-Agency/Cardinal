# Canonical CBOR

Cardinal uses deterministic CBOR (RFC 8949 Section 4.2.1) for internal trust envelopes, graph
events, audit receipts, `.cardinal-thread` bundles and content digests. JSON remains the edge format
for models, MCP, configuration and UI HTTP APIs.

Implementations:

- Python: `for Android/cardinal_cbor.py`
- Rust: `cardinal-core-rust/src/cbor.rs` (no external crates)
- Shared golden vectors: `for Android/tests/test_cardinal_fabric.py`,
  `cardinal-core-rust/tests/golden.rs`

## Encoding rules

- Shortest integer encoding (major types 0 and 1).
- Bignums using RFC 8949 tag 2 (positive) and tag 3 (negative) when outside the 64-bit range.
- Shortest IEEE 754 float encoding: half precision when exact, then single, then double; NaN is
  canonicalized to `f9 7e 00`. Positive/negative zero and infinities are preserved distinctly.
- Definite-length items only for output. Decoder accepts some indefinite-length input but
  `is_canonical()` rejects non-canonical forms.
- Map keys sorted by deterministic CBOR bytewise lexicographic order of their encoded keys
  (shorter key encoding sorts first when one is a prefix of the other).
- Text strings are valid UTF-8.
- Duplicate map keys are rejected.
- `encode_int_key_map` / `decode_int_key_map` convert JSON-style stringified integer keys to/from
  integer-keyed CBOR maps for internal records.
- `digest(data)` is SHA-256 of canonical CBOR bytes; `digest_hex` returns lowercase hex.

## Test vectors

The suite covers RFC 8949 Appendix A values (0, 1, 10, 23, 24, 100, 1000, 1000000, 10^12,
negative ints, half/single/double floats, -0.0, infinities, strings, arrays, maps), bignums,
integer-key maps, canonicalization failures (unsorted maps, duplicate keys, trailing bytes,
truncated items) and two full envelope vectors shared byte-for-byte between Python and Rust.

A tiny canonical map example (`{"a": 1}`) encodes as `a1616101`; a canonical map never contains
non-canonical duplicate keys or unsorted deterministically encoded keys.

The full envelope hex constants and expected SHA-256 hashes live in the test files above and are
checked by `cargo test` and the Python suite.

## Security notes

- Hash chaining uses SHA-256 over `prev_hash || canonical_envelope_cbor`; a deterministic encoder is
  required so the same logical event always has the same bytes and hash.
- Decoders bound nesting/lengths and raise typed errors instead of panicking; Rust FFI catches
  panics at the C ABI boundary.
- Canonical CBOR is an encoding discipline, not encryption. Secrets must not be exported in default
  `.cardinal-thread` bundles; see [GRAPH.md](GRAPH.md).
