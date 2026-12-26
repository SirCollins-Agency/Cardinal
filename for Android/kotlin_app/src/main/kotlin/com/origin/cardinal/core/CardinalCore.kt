package com.origin.cardinal.core

import org.json.JSONObject

/**
 * Runtime bridge to the packaged Rust core (cardinal-core-rust -> libcardinal_core.so).
 *
 * The library is loaded as soon as this object is touched, including engine startup and Python
 * runtime verification calls. It is built from the same crate whose golden vectors are tested by
 * `cargo test`; the native side is loaded for both shipped ABIs (arm64-v8a and x86_64).
 */
object CardinalCore {
    private val loadError: String? = try {
        System.loadLibrary("cardinal_core")
        null
    } catch (failure: Throwable) {
        "${failure.javaClass.simpleName}: ${failure.message ?: "library load failed"}"
    }

    @JvmStatic fun isLoaded(): Boolean = loadError == null

    @JvmStatic fun loadError(): String = loadError ?: ""

    @JvmStatic fun statusJson(): String {
        val status = JSONObject()
            .put("available", loadError == null)
            .put("library", "cardinal_core")
        if (loadError == null) {
            try {
                status.put("version", nativeVersion())
            } catch (failure: Throwable) {
                status.put("available", false)
                status.put("error", "${failure.javaClass.simpleName}: ${failure.message ?: "native call failed"}")
            }
        } else {
            status.put("error", loadError)
        }
        return status.toString()
    }

    @JvmStatic fun verifyThread(raw: ByteArray): String {
        if (loadError != null) {
            return JSONObject()
                .put("ok", false)
                .put("available", false)
                .put("library", "cardinal_core")
                .put("error", "cardinal-core native library unavailable: $loadError")
                .toString()
        }
        return try {
            nativeVerifyThread(raw)
        } catch (failure: Throwable) {
            JSONObject()
                .put("ok", false)
                .put("available", true)
                .put("library", "cardinal_core")
                .put("error", "cardinal-core native call failed: ${failure.javaClass.simpleName}: ${failure.message ?: "unknown error"}")
                .toString()
        }
    }

    @JvmStatic fun isCanonical(raw: ByteArray): Boolean =
        if (loadError == null) {
            try {
                nativeIsCanonical(raw)
            } catch (_: Throwable) {
                false
            }
        } else {
            false
        }

    @JvmStatic fun sha256Hex(raw: ByteArray): String =
        if (loadError == null) {
            try {
                nativeSha256(raw)
            } catch (_: Throwable) {
                ""
            }
        } else {
            ""
        }

    private external fun nativeVersion(): String
    private external fun nativeVerifyThread(raw: ByteArray): String
    private external fun nativeIsCanonical(raw: ByteArray): Boolean
    private external fun nativeSha256(raw: ByteArray): String
}
