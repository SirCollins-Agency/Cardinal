// JNI wrapper for the packaged Rust cardinal-core runtime library.
// Built by CMake into libcardinal_core.so and linked with the staticlib produced from
// cardinal-core-rust. Kotlin's com.origin.cardinal.core.CardinalCore loads this library.

#include <jni.h>

#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

extern "C" {
const char * cardinal_core_version();
// Returns 0 when JSON was written, -2 when the caller must retry with out_required bytes.
int32_t cardinal_core_verify_thread(const uint8_t * data, size_t len, char * out,
                                    size_t out_capacity, size_t * out_required);
int32_t cardinal_core_is_canonical(const uint8_t * data, size_t len);
int32_t cardinal_core_sha256(const uint8_t * data, size_t len, uint8_t * out);
}

namespace {

constexpr size_t MAX_THREAD_BUNDLE_BYTES = 256ULL * 1024ULL * 1024ULL;

jstring new_string(JNIEnv * env, const std::string & value) {
    if (env == nullptr) return nullptr;
    return env->NewStringUTF(value.c_str());
}

std::string hex(const uint8_t * data, size_t length) {
    static constexpr char DIGITS[] = "0123456789abcdef";
    std::string out;
    out.reserve(length * 2);
    for (size_t index = 0; index < length; ++index) {
        out.push_back(DIGITS[data[index] >> 4]);
        out.push_back(DIGITS[data[index] & 0x0f]);
    }
    return out;
}

std::string unavailable_json(const char * message) {
    return std::string("{\"ok\":false,\"available\":false,\"error\":\"") + message + "\"}";
}

}  // namespace

extern "C" JNIEXPORT jstring JNICALL
Java_com_origin_cardinal_core_CardinalCore_nativeVersion(JNIEnv * env, jobject) {
    const char * version = cardinal_core_version();
    if (version == nullptr) return nullptr;
    return new_string(env, version);
}

extern "C" JNIEXPORT jstring JNICALL
Java_com_origin_cardinal_core_CardinalCore_nativeVerifyThread(JNIEnv * env, jobject, jbyteArray raw) {
    if (env == nullptr || raw == nullptr) return nullptr;
    const jsize length = env->GetArrayLength(raw);
    if (length < 0 || static_cast<size_t>(length) > MAX_THREAD_BUNDLE_BYTES) {
        return new_string(env, unavailable_json("thread bundle is too large"));
    }
    std::vector<uint8_t> bytes(static_cast<size_t>(length));
    if (length > 0) {
        env->GetByteArrayRegion(raw, 0, length, reinterpret_cast<jbyte *>(bytes.data()));
        if (env->ExceptionCheck()) return nullptr;
    }
    size_t required = 0;
    int32_t result = cardinal_core_verify_thread(bytes.data(), bytes.size(), nullptr, 0, &required);
    if (result != -2 || required == 0) {
        return new_string(env, unavailable_json("native verifier returned no result size"));
    }
    std::string output(required, '\0');
    result = cardinal_core_verify_thread(bytes.data(), bytes.size(), output.data(), output.size(),
                                         &required);
    if (result != 0) {
        return new_string(env, unavailable_json("native verifier could not write its result"));
    }
    return new_string(env, output.c_str());
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_origin_cardinal_core_CardinalCore_nativeIsCanonical(JNIEnv * env, jobject, jbyteArray raw) {
    if (env == nullptr || raw == nullptr) return JNI_FALSE;
    const jsize length = env->GetArrayLength(raw);
    if (length < 0 || static_cast<size_t>(length) > MAX_THREAD_BUNDLE_BYTES) return JNI_FALSE;
    std::vector<uint8_t> bytes(static_cast<size_t>(length));
    if (length > 0) {
        env->GetByteArrayRegion(raw, 0, length, reinterpret_cast<jbyte *>(bytes.data()));
        if (env->ExceptionCheck()) return JNI_FALSE;
    }
    return cardinal_core_is_canonical(bytes.data(), bytes.size()) == 1 ? JNI_TRUE : JNI_FALSE;
}

extern "C" JNIEXPORT jstring JNICALL
Java_com_origin_cardinal_core_CardinalCore_nativeSha256(JNIEnv * env, jobject, jbyteArray raw) {
    if (env == nullptr || raw == nullptr) return nullptr;
    const jsize length = env->GetArrayLength(raw);
    if (length < 0 || static_cast<size_t>(length) > MAX_THREAD_BUNDLE_BYTES) return nullptr;
    std::vector<uint8_t> bytes(static_cast<size_t>(length));
    if (length > 0) {
        env->GetByteArrayRegion(raw, 0, length, reinterpret_cast<jbyte *>(bytes.data()));
        if (env->ExceptionCheck()) return nullptr;
    }
    uint8_t digest[32] = {};
    if (cardinal_core_sha256(bytes.data(), bytes.size(), digest) != 0) return nullptr;
    return new_string(env, hex(digest, sizeof(digest)));
}
