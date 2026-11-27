package ai.aria.mobile.di

import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

internal object ServerUrlPolicy {
    fun normalize(raw: String, allowLocalHttp: Boolean): String {
        val trimmed = raw.trim()
        require(trimmed.isNotEmpty()) { "서버 주소를 입력해 주세요." }
        val candidate = if (trimmed.contains("://")) trimmed else {
            val host = "http://$trimmed".toHttpUrlOrNull()?.host.orEmpty()
            val scheme = if (allowLocalHttp && isLocalHost(host)) "http" else "https"
            "$scheme://$trimmed"
        }
        val url = requireNotNull(candidate.toHttpUrlOrNull()) { "올바른 HTTP/HTTPS 서버 주소를 입력해 주세요." }
        require(url.username.isEmpty() && url.password.isEmpty()) { "서버 주소에 인증 정보를 넣을 수 없어요." }
        require(url.encodedPath == "/" && url.query == null && url.fragment == null) {
            "서버 주소에는 경로, 쿼리 또는 프래그먼트를 넣을 수 없어요."
        }
        require(url.isHttps || (allowLocalHttp && isLocalHost(url.host))) {
            "HTTPS 서버 주소를 사용해 주세요. 로컬 HTTP는 디버그 앱에서만 사용할 수 있어요."
        }
        return url.toString()
    }

    private fun isLocalHost(host: String): Boolean {
        if (host == "localhost" || host == "::1" || host.endsWith(".local")) return true
        if (host.contains(':')) {
            val first = host.substringBefore(':').toIntOrNull(16) ?: return false
            return first in 0xfc00..0xfdff || first in 0xfe80..0xfebf
        }
        val parts = host.split('.')
        if (parts.size != 4) return false
        val octets = parts.map { it.toIntOrNull() ?: return false }
        if (octets.any { it !in 0..255 }) return false
        return octets[0] == 10 || octets[0] == 127 ||
            (octets[0] == 172 && octets[1] in 16..31) ||
            (octets[0] == 192 && octets[1] == 168) ||
            (octets[0] == 169 && octets[1] == 254)
    }
}
