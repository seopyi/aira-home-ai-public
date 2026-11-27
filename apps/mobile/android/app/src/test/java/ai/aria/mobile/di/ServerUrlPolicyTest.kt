package ai.aria.mobile.di

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ServerUrlPolicyTest {
    @Test fun defaultsToHttpsForPublicServersAndAllowsDebugLan() {
        assertEquals("https://aria.example/", ServerUrlPolicy.normalize("aria.example", true))
        assertEquals("http://10.0.2.2:8000/", ServerUrlPolicy.normalize("10.0.2.2:8000", true))
        assertEquals("http://192.168.0.10:8000/", ServerUrlPolicy.normalize("192.168.0.10:8000", true))
        assertEquals("https://192.168.0.10:8000/", ServerUrlPolicy.normalize("192.168.0.10:8000", false))
    }

    @Test fun rejectsPublicHttpAndAllReleaseHttp() {
        for (url in listOf("http://aria.example", "http://8.8.8.8", "http://192.168.0.1.evil.example", "http://[2001:4860:4860::8888]")) {
            assertThrows(IllegalArgumentException::class.java) { ServerUrlPolicy.normalize(url, true) }
        }
        assertThrows(IllegalArgumentException::class.java) { ServerUrlPolicy.normalize("http://10.0.2.2:8000", false) }
    }

    @Test fun rejectsCredentialsUnsupportedSchemesAndExtraUrlParts() {
        for (url in listOf("", "ftp://aria.example", "https://user:pass@aria.example", "https://aria.example/path", "https://aria.example?key=secret", "https://aria.example#fragment")) {
            assertThrows(IllegalArgumentException::class.java) { ServerUrlPolicy.normalize(url, true) }
        }
    }
}
