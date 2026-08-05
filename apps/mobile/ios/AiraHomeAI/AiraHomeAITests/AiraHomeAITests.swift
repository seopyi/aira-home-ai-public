//
//  AiraHomeAITests.swift
//  AiraHomeAITests
//
//  Created by LeeHoseop on 4/11/26.
//

import Testing
@testable import AiraHomeAI

struct AiraHomeAITests {

    @Test func serverURLNormalization() {
        #expect(AppSettings.normalize("192.168.0.10:8000") == "http://192.168.0.10:8000/")
        #expect(AppSettings.normalize("https://aria.example.com") == "https://aria.example.com/")
        #expect(AppSettings.normalize("   ") == AppSettings.defaultServerUrl)
        #expect(AppSettings.isValidServerURL("192.168.0.10:8000"))
        #expect(!AppSettings.isValidServerURL("http:///missing-host"))
    }

    @Test func localhostDetection() {
        #expect(AppSettings.isLocalhost("localhost:8000"))
        #expect(AppSettings.isLocalhost("http://127.0.0.1:8000"))
        #expect(!AppSettings.isLocalhost("http://192.168.0.10:8000"))
    }

    @Test func localizedErrorsStayUserReadable() {
        #expect(AriaError.invalidURL.errorDescription == "잘못된 서버 주소예요.")
        #expect(AriaError.httpError(503).errorDescription == "서버 오류: HTTP 503")
    }

}
