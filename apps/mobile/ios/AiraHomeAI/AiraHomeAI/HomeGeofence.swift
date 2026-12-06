import Foundation
import CoreLocation
import Combine
#if os(iOS)
import UIKit
#endif

/// 집 반경 경계 이벤트.
enum GeofenceEvent: Equatable { case enter, exit }

/// 경계 이벤트 → 보낼 모드. 위치 API와 분리해 단위 테스트한다.
///
/// 규칙
/// - 자동 전환이 꺼져 있거나 집이 등록되지 않았으면 아무것도 보내지 않는다.
/// - 들어오면 `home`, 나가면 `away`.
/// - 수동 버튼은 따로 기록하지 않는다. 지역 모니터링은 경계를 넘을 때만 알려 주므로
///   수동으로 바꾼 모드는 다음 경계 이벤트까지 그대로 유지된다.
/// - 같은 이벤트가 연달아 오면(iOS가 중복 통지) 두 번째는 무시한다.
struct GeofencePolicy {
    static func mode(for event: GeofenceEvent, enabled: Bool, hasHome: Bool, lastEvent: GeofenceEvent?) -> String? {
        guard enabled, hasHome, event != lastEvent else { return nil }
        return event == .enter ? "home" : "away"
    }
}

/// CLLocationManager를 감싼 프로토콜. 테스트에서는 목으로 바꾼다.
protocol RegionMonitoring: AnyObject {
    var authorization: CLAuthorizationStatus { get }
    var onEvent: ((GeofenceEvent) -> Void)? { get set }
    var onLocation: ((CLLocation?) -> Void)? { get set }
    var onAuthorizationChange: (() -> Void)? { get set }
    func requestAlways()
    func requestCurrentLocation()
    func monitor(center: CLLocationCoordinate2D, radius: Double, identifier: String)
    func stopMonitoring(identifier: String)
}

final class CoreLocationRegionMonitor: NSObject, RegionMonitoring, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    var onEvent: ((GeofenceEvent) -> Void)?
    var onLocation: ((CLLocation?) -> Void)?
    var onAuthorizationChange: (() -> Void)?

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
    }

    var authorization: CLAuthorizationStatus { manager.authorizationStatus }
    func requestAlways() {
        // iOS는 "사용 중"을 먼저 받은 뒤에야 "항상"을 다시 물어본다.
        if manager.authorizationStatus == .notDetermined { manager.requestWhenInUseAuthorization() }
        else { manager.requestAlwaysAuthorization() }
    }
    func requestCurrentLocation() { manager.requestLocation() }
    func monitor(center: CLLocationCoordinate2D, radius: Double, identifier: String) {
        let region = CLCircularRegion(center: center, radius: min(radius, manager.maximumRegionMonitoringDistance), identifier: identifier)
        region.notifyOnEntry = true
        region.notifyOnExit = true
        manager.startMonitoring(for: region)
    }
    func stopMonitoring(identifier: String) {
        for region in manager.monitoredRegions where region.identifier == identifier { manager.stopMonitoring(for: region) }
    }

    func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) { onEvent?(.enter) }
    func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) { onEvent?(.exit) }
    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) { onLocation?(locations.last) }
    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) { onLocation?(nil) }
    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .authorizedWhenInUse { manager.requestAlwaysAuthorization() }
        onAuthorizationChange?()
    }
}

/// 집 좌표·설정은 이 기기의 UserDefaults에만 둔다(서버로 보내지 않는다).
@MainActor
final class HomeGeofence: ObservableObject {
    static let shared = HomeGeofence()
    static let regionId = "aria.home"

    @Published private(set) var enabled: Bool
    @Published private(set) var home: CLLocationCoordinate2D?
    @Published var radius: Double { didSet { defaults.set(radius, forKey: Keys.radius); restartMonitoring() } }
    @Published private(set) var message = ""
    @Published private(set) var authorization: CLAuthorizationStatus

    private let monitor: RegionMonitoring
    private let defaults: UserDefaults
    private let send: (String) async throws -> Void
    private var pendingRegister = false

    private enum Keys {
        static let enabled = "geofence.enabled", lat = "geofence.lat", lon = "geofence.lon"
        static let radius = "geofence.radius", lastEvent = "geofence.lastEvent"
    }

    init(monitor: RegionMonitoring = CoreLocationRegionMonitor(),
         defaults: UserDefaults = .standard,
         send: ((String) async throws -> Void)? = nil) {
        self.monitor = monitor
        self.defaults = defaults
        self.send = send ?? { mode in _ = try await AriaAPI(baseUrl: AppSettings.shared.serverUrl).setHomeMode(mode) }
        enabled = defaults.bool(forKey: Keys.enabled)
        let r = defaults.double(forKey: Keys.radius)
        radius = r > 0 ? r : 150
        if defaults.object(forKey: Keys.lat) != nil {
            home = CLLocationCoordinate2D(latitude: defaults.double(forKey: Keys.lat), longitude: defaults.double(forKey: Keys.lon))
        }
        authorization = monitor.authorization
        monitor.onEvent = { [weak self] event in Task { @MainActor in await self?.handle(event) } }
        monitor.onLocation = { [weak self] location in Task { @MainActor in await self?.didLocate(location) } }
        monitor.onAuthorizationChange = { [weak self] in Task { @MainActor in self?.authorizationChanged() } }
    }

    /// 앱 시작(백그라운드 재실행 포함) 때 불러 델리게이트를 살려 둔다.
    func start() { restartMonitoring() }

    var hasAlwaysPermission: Bool { authorization == .authorizedAlways }

    func setEnabled(_ on: Bool) {
        enabled = on
        defaults.set(on, forKey: Keys.enabled)
        if on && !hasAlwaysPermission { monitor.requestAlways() }
        restartMonitoring()
        message = on ? (home == nil ? "‘지금 위치를 집으로 등록’을 눌러 주세요." : "집 반경을 지켜보고 있어요.") : "자동 전환을 껐어요."
    }

    func registerCurrentLocationAsHome() {
        pendingRegister = true
        message = "현재 위치를 확인하는 중이에요."
        if authorization == .notDetermined { monitor.requestAlways() }
        monitor.requestCurrentLocation()
    }

    func handle(_ event: GeofenceEvent) async {
        let last = (defaults.string(forKey: Keys.lastEvent)).map { $0 == "enter" ? GeofenceEvent.enter : .exit }
        guard let mode = GeofencePolicy.mode(for: event, enabled: enabled, hasHome: home != nil, lastEvent: last) else { return }
        defaults.set(event == .enter ? "enter" : "exit", forKey: Keys.lastEvent)
        await sendInBackground(mode)
    }

    private func didLocate(_ location: CLLocation?) async {
        guard pendingRegister else { return }
        pendingRegister = false
        guard let location else { message = "위치를 가져오지 못했어요. 위치 권한을 확인해 주세요."; return }
        home = location.coordinate
        defaults.set(location.coordinate.latitude, forKey: Keys.lat)
        defaults.set(location.coordinate.longitude, forKey: Keys.lon)
        defaults.set("enter", forKey: Keys.lastEvent)   // 지금 집 안에 있다.
        restartMonitoring()
        message = "지금 위치를 집으로 등록했어요."
    }

    private func authorizationChanged() {
        authorization = monitor.authorization
        restartMonitoring()
    }

    private func restartMonitoring() {
        monitor.stopMonitoring(identifier: Self.regionId)
        guard enabled, let home else { return }
        monitor.monitor(center: home, radius: radius, identifier: Self.regionId)
    }

    /// 지역 이벤트로 백그라운드에서 깨어났을 때 요청이 끝날 시간을 얻는다.
    private func sendInBackground(_ mode: String) async {
        #if os(iOS)
        let task = UIApplication.shared.beginBackgroundTask(withName: "aria.homeMode")
        defer { if task != .invalid { UIApplication.shared.endBackgroundTask(task) } }
        #endif
        do {
            try await send(mode)
            message = mode == "home" ? "집에 들어와서 ‘집에 있어요’로 바꿨어요." : "집을 나가서 ‘외출 중’으로 바꿨어요."
            NotificationCenter.default.post(name: .ariaHomeModeChanged, object: mode)
        } catch {
            message = "자동 전환을 서버에 저장하지 못했어요."
        }
    }
}

extension Notification.Name {
    static let ariaHomeModeChanged = Notification.Name("aria.homeModeChanged")
}
