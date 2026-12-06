import SwiftUI
import UserNotifications
#if os(iOS)
import UIKit
#endif

#if canImport(FirebaseCore)
import FirebaseCore
#endif
#if canImport(FirebaseMessaging)
import FirebaseMessaging
#endif

extension Notification.Name {
    static let ariaOpenDestination = Notification.Name("aria.openDestination")
}

@MainActor
final class PracticeNotificationRoute {
    struct Request { let error: String?; let action: String }
    static let shared = PracticeNotificationRoute()
    private var pending: Request?

    func open(error: String?, action: String = "open_goals") {
        pending = Request(error: error, action: action)
        NotificationCenter.default.post(name: .ariaOpenDestination, object: action, userInfo: error.map { ["error": $0] })
    }

    func take() -> Request? {
        defer { pending = nil }
        return pending
    }
}

@main
struct AiraHomeAIApp: App {
    #if os(iOS)
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate
    #endif

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

// MARK: - AppDelegate

#if os(iOS)
class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {

    static var remotePushConfigured: Bool {
        #if canImport(FirebaseCore) && canImport(FirebaseMessaging)
        return Bundle.main.path(forResource: "GoogleService-Info", ofType: "plist") != nil
        #else
        return false
        #endif
    }

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        // 집 반경 이벤트로 백그라운드 재실행되면 위치 델리게이트를 바로 살려야 이벤트를 받는다.
        HomeGeofence.shared.start()
        UNUserNotificationCenter.current().setNotificationCategories([
            UNNotificationCategory(identifier: "ARIA_PRACTICE", actions: [
                UNNotificationAction(identifier: "practice_done", title: "오늘 했어요", options: [.foreground]),
                UNNotificationAction(identifier: "practice_rest", title: "오늘은 쉬기", options: [.foreground])
            ], intentIdentifiers: [])
        ])
        #if canImport(FirebaseCore) && canImport(FirebaseMessaging)
        if FirebaseApp.app() == nil,
           Bundle.main.path(forResource: "GoogleService-Info", ofType: "plist") != nil {
            FirebaseApp.configure()
            Messaging.messaging().delegate = self
        }
        #endif
        Task { await Self.registerForRemoteNotificationsIfAuthorized() }
        return true
    }

    static func requestNotificationAuthorization() async -> Bool {
        do {
            let granted = try await UNUserNotificationCenter.current().requestAuthorization(
                options: [.alert, .sound, .badge]
            )
            if granted && remotePushConfigured {
                await MainActor.run {
                    UIApplication.shared.registerForRemoteNotifications()
                }
            }
            return granted
        } catch {
            print("[ARIA] 알림 권한 요청 실패: \(error)")
            return false
        }
    }

    private static func registerForRemoteNotificationsIfAuthorized() async {
        guard remotePushConfigured else { return }
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        guard settings.authorizationStatus == .authorized
                || settings.authorizationStatus == .provisional
                || settings.authorizationStatus == .ephemeral else { return }
        await MainActor.run {
            UIApplication.shared.registerForRemoteNotifications()
        }
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        #if canImport(FirebaseMessaging)
        guard FirebaseApp.app() != nil else {
            print("[ARIA] Firebase 설정 파일이 없어 APNs 토큰을 서버에 등록하지 않았어요.")
            return
        }
        Messaging.messaging().apnsToken = deviceToken
        Messaging.messaging().token { token, error in
            if let error {
                print("[ARIA] FCM 토큰 발급 실패: \(error)")
                return
            }
            guard let token, !token.isEmpty else { return }
            Self.uploadFCMToken(token)
        }
        #else
        print("[ARIA] FirebaseMessaging 패키지가 없어 APNs 토큰을 서버에 등록하지 않았어요.")
        #endif
    }

    private static func uploadFCMToken(_ token: String) {
        Task {
            do {
                try await AriaAPI(baseUrl: AppSettings.shared.serverUrl).registerFCMToken(token)
            } catch {
                print("[ARIA] FCM 토큰 서버 등록 실패: \(error)")
            }
        }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        print("[ARIA] APNs 등록 실패: \(error)")
    }

    // 앱 포그라운드에서 알림 수신 시 배너 표시
    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        if let scope = notification.request.content.userInfo["source_scope"] as? String,
           scope != AppSettings.shared.connectionScope {
            completionHandler([])
            return
        }
        completionHandler([.banner, .sound, .badge])
    }

    // 알림 탭했을 때 처리
    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let userInfo = response.notification.request.content.userInfo
        if let scope = userInfo["source_scope"] as? String, scope != AppSettings.shared.connectionScope {
            completionHandler()
            return
        }
        if userInfo["alarm_type"] as? String == "goal_nudge" {
            Task { @MainActor in
                var errorMessage: String?
                if response.actionIdentifier == "practice_done" || response.actionIdentifier == "practice_rest" {
                    let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)
                    if let goalId = userInfo["goal_id"] as? String,
                       userInfo["user_id"] as? String == api.userId,
                       let day = userInfo["recorded_on"] as? String,
                       day == GoalReminderClock.day(Date()) {
                        do {
                            _ = try await api.goalCheckin(goalId, eventType: response.actionIdentifier == "practice_done" ? "practice" : "rest", recordedOn: day)
                        } catch { errorMessage = "기록을 저장하지 못했어요. 꾸준히 탭에서 다시 남겨 주세요. " + error.localizedDescription }
                    } else { errorMessage = "이 알림의 날짜나 사용자가 달라요. 꾸준히 탭에서 오늘의 기록을 남겨 주세요." }
                }
                PracticeNotificationRoute.shared.open(error: errorMessage)
                completionHandler()
            }
            return
        }
        if let action = userInfo["action"] as? String, !action.isEmpty {
            Task { @MainActor in
                PracticeNotificationRoute.shared.open(error: nil, action: action)
            }
        }
        completionHandler()
    }
}

#if canImport(FirebaseMessaging)
extension AppDelegate: MessagingDelegate {
    func messaging(_ messaging: Messaging, didReceiveRegistrationToken fcmToken: String?) {
        guard let fcmToken, !fcmToken.isEmpty else { return }
        Self.uploadFCMToken(fcmToken)
    }
}
#endif
#endif
