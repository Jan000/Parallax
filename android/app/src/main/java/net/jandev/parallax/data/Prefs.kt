package net.jandev.parallax.data

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore("settings")

data class ServerConfig(val url: String, val token: String) {
    val isComplete get() = url.isNotBlank() && token.isNotBlank()
}

class Prefs(private val context: Context) {
    private val kUrl = stringPreferencesKey("server_url")
    private val kToken = stringPreferencesKey("api_token")

    val server: Flow<ServerConfig> = context.dataStore.data.map {
        ServerConfig(it[kUrl] ?: DEFAULT_URL, it[kToken] ?: "")
    }

    suspend fun save(cfg: ServerConfig) {
        context.dataStore.edit {
            it[kUrl] = cfg.url.trim()
            it[kToken] = cfg.token.trim()
        }
    }

    companion object {
        const val DEFAULT_URL = "http://100.78.107.1:8100"
    }
}
