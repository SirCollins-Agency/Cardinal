package com.origin.cardinal.localmodels

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LocalModelContextTest {
    private val model = "qwen3.5-0.8b-q4-k-m"
    private val gib = 1024L * 1024 * 1024

    @Test
    fun autoPlanFallsBackInsteadOfFailingWhenMemoryIsTight() {
        val plan = LocalModelContext.plan(
            modelId = model,
            modelBytes = 532517120L,
            installedSha256 = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 128L * 1024 * 1024,
            availableSwapBytes = 0L,
            lowMemory = true,
            memoryMode = "balanced",
        )

        assertEquals(4096, plan.contextTokens)
        assertEquals(4096, plan.recommendedTokens)
        assertFalse(plan.feasible)
        assertTrue(plan.supportedContextTokens.contains(512))
    }

    @Test
    fun autoPlanKeepsNormalRecommendationWhenMemoryAllows() {
        val plan = LocalModelContext.plan(
            modelId = model,
            modelBytes = 532517120L,
            installedSha256 = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 8 * gib,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
        )

        assertEquals(LocalModelContext.AUTO_CONTEXT_CEILING, plan.contextTokens)
        assertTrue(plan.feasible)
    }


    @Test
    fun thirtyFiveGigabyteRamClassIsSupportedWithoutBlockingChatStart() {
        // A 3.5 GB phone reports roughly 1.3-1.5 GB available after Android and other apps.
        val plan = LocalModelContext.plan(
            modelId = model,
            modelBytes = 532517120L,
            installedSha256 = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 1400L * 1024 * 1024,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
        )

        // Conservative estimate may be tight at this reading, but startup still gets a
        // context to try; the native bridge then halves the context on a real OOM.
        assertEquals(4096, plan.contextTokens)
        assertFalse(plan.feasible)
    }

    @Test
    fun thirtyFiveGigabyteRamClassPlansFourKWhenMemoryAllows() {
        // 1.56 GiB available leaves room for 4K but not 8K, the normal reading on a
        // 3.5-4 GB phone with several apps already resident.
        val plan = LocalModelContext.plan(
            modelId = model,
            modelBytes = 532517120L,
            installedSha256 = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 1600L * 1024 * 1024,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
        )

        assertEquals(4096, plan.contextTokens)
        assertTrue(plan.feasible)
    }

    @Test
    fun arbitraryImportedGgufUsesInstalledMetadataLimit() {
        assertEquals(65536, LocalModelContext.modelMaximumTokens("my-org.custom-model", 65536))
        assertEquals(32768, LocalModelContext.modelMaximumTokens("my-org.custom-model"))
        assertEquals(LocalModelContext.MAX_MODEL_CONTEXT_TOKENS,
            LocalModelContext.modelMaximumTokens("my-org.custom-model", 10_000_000))
        // A user import whose name happens to start with a catalog prefix is not pinned to its cap.
        assertEquals(131072, LocalModelContext.modelMaximumTokens("qwen3-custom-model", 131072))
    }

    @Test
    fun importedGgufPlansExplicitContextFromInstalledMetadata() {
        val plan = LocalModelContext.plan(
            modelId = "my-org.custom-model",
            modelBytes = 700L * 1024 * 1024,
            installedSha256 = null,
            loadedModelId = null,
            requestedTokens = 65536,
            availableRamBytes = 12 * gib,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
            installedModelMaximumTokens = 65536,
        )

        assertEquals(65536, plan.contextTokens)
        assertEquals(65536, plan.modelMaximumTokens)
        assertTrue(plan.feasible)
        assertTrue(plan.supportedContextTokens.contains(65536))
    }


    @Test
    fun generatedContextPresetsIncludeSmallTrainedMaximum() {
        val plan = LocalModelContext.plan(
            modelId = "my-org.custom-model",
            modelBytes = 700L * 1024 * 1024,
            installedSha256 = null,
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 4 * gib,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
            installedModelMaximumTokens = 2048,
        )

        assertEquals(2048, plan.modelMaximumTokens)
        assertEquals(2048, plan.contextTokens)
        assertTrue(plan.supportedContextTokens.contains(2048))
    }

    @Test
    fun importedGgufAutoPlanKeepsAdvisoryFallbackOnLowMemory() {
        val plan = LocalModelContext.plan(
            modelId = "my-org.custom-model",
            modelBytes = 700L * 1024 * 1024,
            installedSha256 = null,
            loadedModelId = null,
            requestedTokens = 0,
            availableRamBytes = 64L * 1024 * 1024,
            availableSwapBytes = 0L,
            lowMemory = true,
            memoryMode = "balanced",
            installedModelMaximumTokens = 4096,
        )

        assertEquals(4096, plan.contextTokens)
        assertFalse(plan.feasible)
    }

    @Test
    fun explicitContextRemainsAdvisoryOnLowMemory() {
        val plan = LocalModelContext.plan(
            modelId = model,
            modelBytes = 532517120L,
            installedSha256 = null,
            loadedModelId = null,
            requestedTokens = 16384,
            availableRamBytes = 128L * 1024 * 1024,
            availableSwapBytes = 0L,
            lowMemory = false,
            memoryMode = "balanced",
        )

        assertEquals(16384, plan.contextTokens)
        assertFalse(plan.feasible)
    }
}
