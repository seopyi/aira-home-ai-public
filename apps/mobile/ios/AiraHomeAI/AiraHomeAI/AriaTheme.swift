import SwiftUI

enum AriaTheme {
    // Background
    static let bg       = Color(red: 0.047, green: 0.047, blue: 0.055)   // #0C0C0E
    static let surface  = Color.white.opacity(0.04)
    static let surface2 = Color.white.opacity(0.08)
    static let hairline = Color.white.opacity(0.07)

    // Accent
    static let mint     = Color(red: 0.0, green: 0.824, blue: 0.725)
    static let mintDim  = Color(red: 0.0, green: 0.824, blue: 0.725).opacity(0.15)
    static let purple   = Color(red: 0.627, green: 0.392, blue: 1.0)
    static let amber    = Color(red: 1.0, green: 0.706, blue: 0.196)
    static let gold     = Color(red: 0.93, green: 0.76, blue: 0.42)
    static let rose     = Color(red: 1.0, green: 0.43, blue: 0.50)
    static let sage     = Color(red: 0.54, green: 0.66, blue: 0.53)

    // Urgency
    static let urgent   = Color(red: 1.0,   green: 0.278, blue: 0.341)   // #FF4757
    static let warn     = Color(red: 1.0,   green: 0.647, blue: 0.0)     // #FFA500
    static let calm     = Color(white: 1, opacity: 0.38)

    // Text
    static let textPrimary   = Color.white.opacity(0.92)
    static let textSecondary = Color.white.opacity(0.55)
    static let textDim       = Color.white.opacity(0.30)

    // Fonts
    static func wordmark() -> Font { .system(size: 13, weight: .medium, design: .monospaced) }
    static func title()    -> Font { .system(size: 20, weight: .bold) }
    static func heading()  -> Font { .system(size: 17, weight: .semibold) }
    static func body()     -> Font { .system(size: 14, weight: .regular) }
    static func caption()  -> Font { .system(size: 11, weight: .medium) }
    static func label()    -> Font { .system(size: 10, weight: .semibold) }
    static func editorial(_ size: CGFloat, weight: Font.Weight = .light) -> Font {
        .system(size: size, weight: weight, design: .serif)
    }
    static func mono(_ size: CGFloat, weight: Font.Weight = .medium) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
}

// MARK: - Reusable Card

struct AriaCard<Content: View>: View {
    var padding: CGFloat = 16
    @ViewBuilder let content: () -> Content

    var body: some View {
        RoundedRectangle(cornerRadius: 14, style: .continuous)
            .fill(AriaTheme.surface)
            .overlay(
                content()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(padding)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(AriaTheme.hairline, lineWidth: 1)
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
            .tracking(1.0)
    }
}

struct AriaTopBar: View {
    var trailingIcon: String? = nil
    var trailingAction: (() -> Void)? = nil

    var body: some View {
        HStack {
            Text("ARIA")
                .font(AriaTheme.wordmark())
                .tracking(3.0)
                .foregroundColor(AriaTheme.textPrimary)

            Spacer()

            if let trailingIcon {
                Button(action: { trailingAction?() }) {
                    Image(systemName: trailingIcon)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundColor(AriaTheme.textSecondary)
                        .frame(width: 34, height: 34)
                        .background(Circle().fill(AriaTheme.surface2))
                        .overlay(Circle().strokeBorder(AriaTheme.hairline, lineWidth: 1))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 24)
        .padding(.top, 8)
        .padding(.bottom, 10)
    }
}

struct AriaScreenTitle: View {
    let title: String

    var body: some View {
        Text(title)
            .font(AriaTheme.title())
            .foregroundColor(AriaTheme.textPrimary)
            .padding(.horizontal, 20)
            .padding(.bottom, 16)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}
