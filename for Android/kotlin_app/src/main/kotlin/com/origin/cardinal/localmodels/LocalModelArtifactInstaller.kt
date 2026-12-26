package com.origin.cardinal.localmodels

import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.time.Instant
import org.json.JSONObject

object LocalModelArtifactInstaller {
    data class Spec(val id: String, val bytes: Long, val sha256: String, val revision: String)

    const val MAX_MODEL_BYTES = 16L * 1024 * 1024 * 1024
    private val MODEL_ID = Regex("[a-z0-9][a-z0-9.-]{0,95}")

    fun validModelId(id: String): Boolean = MODEL_ID.matches(id) && ".." !in id

    /** Install any user-selected GGUF under a safe id; computes and records its SHA-256. */
    @Synchronized
    fun importModel(root: File, modelId: String, source: InputStream): Spec {
        require(validModelId(modelId)) { "模型名称只能包含小写字母、数字、点和短横线" }
        require(root.isDirectory && root.absoluteFile == root.canonicalFile &&
            !Files.isSymbolicLink(root.toPath())) { "本地模型目录不可用" }
        val target = File(root, modelId)
        require(!target.exists() && !Files.isSymbolicLink(target.toPath())) {
            "此模型已有安装目录，请先在模型菜单移除旧文件"
        }
        val temporary = Files.createTempDirectory(root.toPath(), ".model-import-").toFile()
        try {
            val weights = File(temporary, "model.gguf")
            val digest = MessageDigest.getInstance("SHA-256")
            val signature = ByteArray(4)
            var total = 0L
            FileOutputStream(weights).use { output ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    val count = source.read(buffer)
                    if (count < 0) break
                    if (count == 0) continue
                    require(total <= MAX_MODEL_BYTES - count) { "模型文件超过 16 GiB 安全上限" }
                    if (total < signature.size) {
                        System.arraycopy(buffer, 0, signature, total.toInt(),
                            minOf(count, signature.size - total.toInt()))
                    }
                    digest.update(buffer, 0, count)
                    output.write(buffer, 0, count)
                    total += count
                }
                output.fd.sync()
            }
            require(total >= 16L && signature.contentEquals("GGUF".toByteArray())) {
                "模型文件不完整或不是有效的 GGUF 文件"
            }
            val sha256 = digest.digest().joinToString("") { "%02x".format(it) }
            val metadata = JSONObject().put("model_id", modelId).put("size", total)
                .put("sha256", sha256).put("revision", "imported")
                .put("imported", true).put("installed_at", Instant.now().toString())
                .toString().toByteArray(Charsets.UTF_8)
            FileOutputStream(File(temporary, "installed.json")).use { output ->
                output.write(metadata)
                output.fd.sync()
            }
            Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE)
            return Spec(modelId, total, sha256, "imported")
        } finally {
            if (temporary.exists()) temporary.deleteRecursively()
        }
    }

    /** Publish an entire verified pinned install directory; failures leave existing files untouched. */
    @Synchronized
    fun install(root: File, spec: Spec, source: InputStream) {
        require(validModelId(spec.id) &&
            spec.sha256.matches(Regex("[a-f0-9]{64}")) &&
            spec.revision.matches(Regex("[a-f0-9]{40}")) &&
            spec.bytes in 16L..MAX_MODEL_BYTES) { "模型安装记录无效" }
        require(root.isDirectory && root.absoluteFile == root.canonicalFile &&
            !Files.isSymbolicLink(root.toPath())) { "本地模型目录不可用" }
        val target = File(root, spec.id)
        require(!target.exists() && !Files.isSymbolicLink(target.toPath())) {
            "此模型已有安装目录，请先在模型菜单移除旧文件"
        }
        val temporary = Files.createTempDirectory(root.toPath(), ".model-import-").toFile()
        try {
            val weights = File(temporary, "model.gguf")
            val digest = MessageDigest.getInstance("SHA-256")
            val signature = ByteArray(4)
            var total = 0L
            FileOutputStream(weights).use { output ->
                val buffer = ByteArray(1024 * 1024)
                while (true) {
                    val count = source.read(buffer)
                    if (count < 0) break
                    if (count == 0) continue
                    require(count.toLong() <= spec.bytes - total) { "模型文件大于预期大小" }
                    if (total < signature.size) {
                        System.arraycopy(buffer, 0, signature, total.toInt(),
                            minOf(count, signature.size - total.toInt()))
                    }
                    digest.update(buffer, 0, count)
                    output.write(buffer, 0, count)
                    total += count
                }
                output.fd.sync()
            }
            require(total == spec.bytes && signature.contentEquals("GGUF".toByteArray())) {
                "模型文件不完整或格式错误"
            }
            require(digest.digest().joinToString("") { "%02x".format(it) } == spec.sha256) {
                "模型文件校验失败，请选择此版本对应的训练模型"
            }
            val metadata = JSONObject().put("model_id", spec.id).put("size", spec.bytes)
                .put("sha256", spec.sha256).put("revision", spec.revision)
                .put("local_artifact", true).toString().toByteArray(Charsets.UTF_8)
            FileOutputStream(File(temporary, "installed.json")).use { output ->
                output.write(metadata)
                output.fd.sync()
            }
            Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE)
        } finally {
            if (temporary.exists()) temporary.deleteRecursively()
        }
    }
}
