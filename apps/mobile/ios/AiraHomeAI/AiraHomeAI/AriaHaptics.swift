import Foundation

#if os(iOS)
import UIKit
#endif

enum AriaHaptics {
    @MainActor
    static func success() {
        guard AppSettings.shared.hapticResponseEnabled else { return }
        #if os(iOS)
        UINotificationFeedbackGenerator().notificationOccurred(.success)
        #endif
    }

    @MainActor
    static func error() {
        guard AppSettings.shared.hapticResponseEnabled else { return }
        #if os(iOS)
        UINotificationFeedbackGenerator().notificationOccurred(.error)
        #endif
    }
}
