//! Narrow C ABI for the Android runtime JNI bridge (`cardinal_core_jni.cpp`).
//!
//! The runtime loads `libcardinal_core.so` at engine start and uses these entry points for
//! canonical CBOR checks, SHA-256 and full `.cardinal-thread` verification. All pointer
//! handling is confined here and guarded by `catch_unwind` so a Rust panic never unwinds
//! across the C/JNI boundary.

use std::ffi::c_char;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::slice;

use crate::cbor;
use crate::graph::{verify_thread, ThreadSummary};
use crate::sha256;

const VERSION_C: &[u8] = concat!("cardinal-core/", env!("CARGO_PKG_VERSION"), "\0").as_bytes();
const VERSION_JSON: &str = concat!("cardinal-core/", env!("CARGO_PKG_VERSION"));

fn json_escape(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 8);
    for character in value.chars() {
        match character {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            control if (control as u32) < 0x20 => {
                out.push_str(&format!("\\u{:04x}", control as u32));
            }
            other => out.push(other),
        }
    }
    out
}

fn error_json(message: &str) -> String {
    format!(
        "{{\"ok\":false,\"version\":\"{}\",\"error\":\"{}\"}}",
        VERSION_JSON,
        json_escape(message)
    )
}

fn summary_json(summary: &ThreadSummary) -> String {
    format!(
        "{{\"ok\":true,\"version\":\"{}\",\"events\":{},\"nodes\":{},\"edges\":{},\"blobs\":{},\"head\":\"{}\",\"secret_included\":{},\"omitted_secret_events\":{}}}",
        VERSION_JSON,
        summary.events,
        summary.nodes,
        summary.edges,
        summary.blobs,
        summary.head,
        if summary.secret_included { "true" } else { "false" },
        summary.omitted_secret_events
    )
}

fn write_text(
    text: &str,
    out: *mut c_char,
    out_capacity: usize,
    out_required: *mut usize,
) -> i32 {
    let bytes = text.as_bytes();
    let needed = bytes.len() + 1;
    if !out_required.is_null() {
        // SAFETY: caller supplied a valid out pointer for one size_t.
        unsafe {
            *out_required = needed;
        }
    }
    if out.is_null() || out_capacity < needed {
        return -2;
    }
    // SAFETY: out has room for needed bytes and cannot overlap the Rust string above.
    unsafe {
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), out.cast::<u8>(), bytes.len());
        *out.add(bytes.len()) = 0;
    }
    0
}

/// Static NUL-terminated crate version string, e.g. `cardinal-core/1.0.0`.
#[no_mangle]
pub extern "C" fn cardinal_core_version() -> *const c_char {
    VERSION_C.as_ptr().cast::<c_char>()
}

/// Verify a portable `.cardinal-thread` bundle with the shared Rust core.
///
/// Writes a JSON object to `out` when `out_capacity` is large enough. Returns 0 when JSON was
/// written, -2 when the caller should retry with the size reported in `out_required`
/// (including the trailing NUL), or -1 for invalid out-required pointer use.
#[no_mangle]
pub unsafe extern "C" fn cardinal_core_verify_thread(
    data: *const u8,
    len: usize,
    out: *mut c_char,
    out_capacity: usize,
    out_required: *mut usize,
) -> i32 {
    let json = catch_unwind(AssertUnwindSafe(|| {
        if len > 0 && data.is_null() {
            return error_json("thread bundle pointer is null");
        }
        // SAFETY: the JNI wrapper passes a non-null pointer obtained from a Java byte array
        // for the full `len`; an empty array is accepted without dereferencing `data`.
        let raw = if len == 0 {
            &[][..]
        } else {
            unsafe { slice::from_raw_parts(data, len) }
        };
        match verify_thread(raw) {
            Ok(summary) => summary_json(&summary),
            Err(error) => error_json(&error.0),
        }
    }))
    .unwrap_or_else(|_| error_json("cardinal-core verifier panicked"));

    write_text(&json, out, out_capacity, out_required)
}

/// Whether bytes are exactly one deterministic RFC 8949 CBOR item.
#[no_mangle]
pub extern "C" fn cardinal_core_is_canonical(data: *const u8, len: usize) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if len > 0 && data.is_null() {
            return 0;
        }
        // SAFETY: validated non-null for non-empty slices; empty slice does not dereference.
        let raw = if len == 0 {
            &[][..]
        } else {
            unsafe { slice::from_raw_parts(data, len) }
        };
        if cbor::is_canonical(raw) { 1 } else { 0 }
    }))
    .unwrap_or(0)
}

/// SHA-256 of a byte slice; writes the 32 raw digest bytes to `out` and returns 0 on success.
#[no_mangle]
pub unsafe extern "C" fn cardinal_core_sha256(
    data: *const u8,
    len: usize,
    out: *mut u8,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out.is_null() || (len > 0 && data.is_null()) {
            return -1;
        }
        // SAFETY: validated pointer/length pair and non-null 32-byte output buffer.
        let raw = if len == 0 {
            &[][..]
        } else {
            unsafe { slice::from_raw_parts(data, len) }
        };
        let digest = sha256::sha256(raw);
        // SAFETY: caller supplied a 32-byte output buffer.
        unsafe {
            std::ptr::copy_nonoverlapping(digest.as_ptr(), out, digest.len());
        }
        0
    }))
    .unwrap_or(-1)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::CStr;

    #[test]
    fn version_and_canonical_flags_are_exposed() {
        let version = unsafe { CStr::from_ptr(cardinal_core_version()) }
            .to_str()
            .unwrap();
        assert_eq!(version, "cardinal-core/1.0.0");
        let canonical = [0xa1, 0x61, 0x61, 0x01];
        let unsorted = [0xa2, 0x61, 0x62, 0x01, 0x61, 0x61, 0x02];
        assert_eq!(cardinal_core_is_canonical(canonical.as_ptr(), canonical.len()), 1);
        assert_eq!(cardinal_core_is_canonical(unsorted.as_ptr(), unsorted.len()), 0);
    }

    #[test]
    fn sha256_ffi_matches_known_digest() {
        let input = b"abc";
        let mut digest = [0u8; 32];
        let rc = unsafe { cardinal_core_sha256(input.as_ptr(), input.len(), digest.as_mut_ptr()) };
        assert_eq!(rc, 0);
        assert_eq!(
            sha256::hex_encode(&digest),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn verify_thread_ffi_writes_json_and_reports_required_size() {
        let raw = b"";
        let mut required = 0usize;
        let rc = unsafe {
            cardinal_core_verify_thread(raw.as_ptr(), raw.len(), std::ptr::null_mut(), 0, &mut required)
        };
        assert_eq!(rc, -2);
        assert!(required > 1);
        let mut buffer = vec![0u8; required];
        let rc = unsafe {
            cardinal_core_verify_thread(raw.as_ptr(), raw.len(), buffer.as_mut_ptr().cast(), buffer.len(), &mut required)
        };
        assert_eq!(rc, 0);
        let json = unsafe { CStr::from_ptr(buffer.as_ptr().cast()) }
            .to_str()
            .unwrap();
        assert!(json.contains("\"ok\":false"));
        assert!(json.contains("cardinal-core/1.0.0"));
    }
}
