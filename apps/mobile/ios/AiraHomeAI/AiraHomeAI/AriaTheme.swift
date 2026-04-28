import SwiftUI

enum AriaTheme {
    // Background
    static let bg       = Color(red: 0.051, green: 0.051, blue: 0.051)   // #0D0D0D
    static let surface  = Color(white: 1, opacity: 0.06)
    static let surface2 = Color(white: 1, opacity: 0.10)

    // Accent
    static let mint     = Color(red: 0.208, green: 0.878, blue: 0.773)   // #35E0C5
    static let mintDim  = Color(red: 0.208, green: 0.878, blue: 0.773).opacity(0.18)

    // Urgency
    static let urgent   = Color(red: 1.0,   green: 0.278, blue: 0.341)   // #FF4757
    static let warn     = Color(red: 1.0,   green: 0.647, blue: 0.0)     // #FFA500
    static let calm     = Color(white: 1, opacity: 0.38)

    // Text
    static let textPrimary   = Color.white.opacity(0.92)
    static let textSecondary = Color.white.opacity(0.45)
    static let textDim       = Color.white.opacity(0.28)

    // Fonts
    static func title()    -> Font { .system(size: 28, weight: .bold,   design: .rounded) }
    static func heading()  -> Font { .system(size: 17, weight: .semibold) }
    static func body()     -> Font { .system(size: 15, weight: .regular) }
    static func caption()  -> Font { .system(size: 12, weight: .medium) }
    static func label()    -> Font { .system(size: 11, weight: .semibold) }
}

// MARK: - Reusable Card

struct AriaCard<Content: View>: View {
    var padding: CGFloat = 20
    @ViewBuilder let content: () -> Content

    var body: some View {
        RoundedRectangle(cornerRadius: 20, style: .continuous)
            .fill(AriaTheme.surface)
            .overlay(
                content()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(padding)
            )
            .fixedSize(horizontal: false, vertical: true)
    }
}

// MARK: - Section header

struct AriaSectionHeader: View {
    let title: String

    var body: some View {
        Text(title.uppercased())
            .font(AriaTheme.label())
            .foregroundColor(AriaTheme.textDim)
            .tracking(1.2)
    }
}
