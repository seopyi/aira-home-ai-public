import Foundation
import CoreLocation
import Testing
@testable import AiraHomeAI

final class MockRegionMonitor: RegionMonitoring {
    var authorization: CLAuthorizationStatus = .authorizedAlways
    var onEvent: ((GeofenceEvent) -> Void)?
    var onLocation: ((CLLocation?) -> Void)?
    var onAuthorizationChange: (() -> Void)?
    var monitored: [String] = []
    func requestAlways() {}
    func requestCurrentLocation() {}
    func monitor(center: CLLocationCoordinate2D, radius: Double, identifier: String) { monitored.append(identifier) }
    func stopMonitoring(identifier: String) { monitored.removeAll { $0 == identifier } }
}

@MainActor
struct HomeGeofenceTests {
    @Test func policyMapsEventsAndSkipsWhenOffOrDuplicate() {
        #expect(GeofencePolicy.mode(for: .enter, enabled: true, hasHome: true, lastEvent: .exit) == "home")
        #expect(GeofencePolicy.mode(for: .exit, enabled: true, hasHome: true, lastEvent: .enter) == "away")
        #expect(GeofencePolicy.mode(for: .exit, enabled: true, hasHome: true, lastEvent: nil) == "away")
        #expect(GeofencePolicy.mode(for: .exit, enabled: false, hasHome: true, lastEvent: .enter) == nil)
        #expect(GeofencePolicy.mode(for: .exit, enabled: true, hasHome: false, lastEvent: .enter) == nil)
        #expect(GeofencePolicy.mode(for: .exit, enabled: true, hasHome: true, lastEvent: .exit) == nil)
    }

    @Test func registeredHomeSendsModesOnBoundaryEvents() async throws {
        let defaults = try #require(UserDefaults(suiteName: "geofence-test-\(UUID())"))
        defaults.set(37.5, forKey: "geofence.lat"); defaults.set(127.0, forKey: "geofence.lon")
        defaults.set(true, forKey: "geofence.enabled")
        let mock = MockRegionMonitor()
        var sent: [String] = []
        let geo = HomeGeofence(monitor: mock, defaults: defaults, send: { sent.append($0) })
        geo.start()
        #expect(mock.monitored == [HomeGeofence.regionId])
        await geo.handle(.exit)
        await geo.handle(.exit)   // 중복 통지는 무시
        await geo.handle(.enter)
        #expect(sent == ["away", "home"])
        geo.setEnabled(false)
        #expect(mock.monitored.isEmpty)
        await geo.handle(.exit)
        #expect(sent == ["away", "home"])
    }
}
