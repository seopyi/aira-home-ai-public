package ai.aria.mobile.di

import android.content.Context
import ai.aria.mobile.BuildConfig
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.data.remote.AriaApi
import com.squareup.moshi.Moshi
import com.squareup.moshi.kotlin.reflect.KotlinJsonAdapterFactory
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.moshi.MoshiConverterFactory

object AppContainer {
    private const val PREFS_NAME = "aria_mobile_settings"
    private const val KEY_SERVER_URL = "server_url"

    private lateinit var appContext: Context

    @Volatile
    private var currentBaseUrl: String? = null

    @Volatile
    private var currentRepository: AriaRepository? = null

    private val logging = HttpLoggingInterceptor().apply {
        level = if (BuildConfig.DEBUG) HttpLoggingInterceptor.Level.BASIC else HttpLoggingInterceptor.Level.NONE
    }

    private val httpClient: OkHttpClient = OkHttpClient.Builder()
        .addInterceptor(logging)
        .followRedirects(false)
        .followSslRedirects(false)
        .retryOnConnectionFailure(false)
        .build()

    private val moshi: Moshi = Moshi.Builder()
        .add(KotlinJsonAdapterFactory())
        .build()

    fun initialize(context: Context) {
        if (::appContext.isInitialized) {
            return
        }
        appContext = context.applicationContext
        synchronized(this) {
            rebuildRepository(loadStoredBaseUrl())
        }
    }

    val repository: AriaRepository
        get() = synchronized(this) {
            ensureInitialized()
            currentRepository ?: rebuildRepository(loadStoredBaseUrl())
        }

    fun currentServerUrl(): String = synchronized(this) {
        ensureInitialized()
        currentBaseUrl ?: loadStoredBaseUrl()
    }

    fun previewRepository(candidateUrl: String): AriaRepository {
        return buildRepository(normalizeBaseUrl(candidateUrl))
    }

    fun updateServerUrl(candidateUrl: String): String = synchronized(this) {
        ensureInitialized()
        val normalized = normalizeBaseUrl(candidateUrl)
        prefs()
            .edit()
            .putString(KEY_SERVER_URL, normalized)
            .apply()
        rebuildRepository(normalized)
        normalized
    }

    fun resetServerUrl(): String = synchronized(this) {
        ensureInitialized()
        prefs()
            .edit()
            .remove(KEY_SERVER_URL)
            .apply()
        rebuildRepository(loadStoredBaseUrl())
        return currentBaseUrl ?: BuildConfig.ARIA_SERVER_URL
    }

    private fun loadStoredBaseUrl(): String {
        val saved = if (::appContext.isInitialized) {
            prefs().getString(KEY_SERVER_URL, null)
        } else {
            null
        }
        // A saved development HTTP URL must not crash a release upgrade before
        // the user can open Settings. Invalid stored/build URLs use a safe default.
        val fallback = if (BuildConfig.DEBUG) "http://10.0.2.2:8000/" else "https://aria.hoseop.dev/"
        return listOfNotNull(saved, BuildConfig.ARIA_SERVER_URL, fallback).firstNotNullOf { candidate ->
            runCatching { normalizeBaseUrl(candidate) }.getOrNull()
        }
    }

    private fun rebuildRepository(baseUrl: String): AriaRepository {
        val normalized = normalizeBaseUrl(baseUrl)
        val repository = buildRepository(normalized)
        currentBaseUrl = normalized
        currentRepository = repository
        return repository
    }

    private fun buildRepository(baseUrl: String): AriaRepository {
        val retrofit = Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(httpClient)
            .addConverterFactory(MoshiConverterFactory.create(moshi))
            .build()
        val api = retrofit.create(AriaApi::class.java)
        return AriaRepository(api)
    }

    private fun prefs() = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private fun ensureInitialized() {
        check(::appContext.isInitialized) {
            "AppContainer must be initialized before use."
        }
    }

    private fun normalizeBaseUrl(rawValue: String): String {
        return ServerUrlPolicy.normalize(rawValue, allowLocalHttp = BuildConfig.DEBUG)
    }
}
