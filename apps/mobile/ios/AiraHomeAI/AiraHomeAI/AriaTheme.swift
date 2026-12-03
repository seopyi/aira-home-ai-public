import SwiftUI

enum AriaTheme {
    // Background
    static let bg       = Color(red: 0.114, green: 0.122, blue: 0.141)   // #1D1F24
    static let ink      = Color(red: 0.078, green: 0.086, blue: 0.102)   // #14161A, 민트 위 글자
    static let surface  = Color.white.opacity(0.04)
    static let surface2 = Color.white.opacity(0.08)
    static let hairline = Color.white.opacity(0.07)
    static let rule     = Color.white.opacity(0.10)

    // Accent
    static let mint     = Color(red: 0.184, green: 0.890, blue: 0.796)   // #2FE3CB, 지금·누를 수 있는 것
    static let mintDim  = Color(red: 0.184, green: 0.890, blue: 0.796).opacity(0.15)
    static let purple   = Color(red: 0.627, green: 0.392, blue: 1.0)
    static let amber    = Color(red: 1.0, green: 0.706, blue: 0.196)
    static let gold     = Color(red: 0.93, green: 0.76, blue: 0.42)
    static let rose     = Color(red: 1.0, green: 0.43, blue: 0.50)
    static let sage     = Color(red: 0.54, green: 0.66, blue: 0.53)

    // 종류별 아이콘 색
    static let kindEvent   = gold                                            // 일정 #EDC26B
    static let kindWeather = Color(red: 0.525, green: 0.827, blue: 0.969)    // 날씨 #86D3F7
    static let kindSleep   = Color(red: 0.761, green: 0.663, blue: 1.0)      // 수면·기상 #C2A9FF
    static let kindTodo    = Color(red: 0.620, green: 0.859, blue: 0.659)    // 할 일 #9EDBA8
    static let kindShop    = Color(red: 0.957, green: 0.678, blue: 0.788)    // 장보기 #F4ADC9
    static let kindNote    = Color.white.opacity(0.7)

    // Urgency
    static let urgent   = Color(red: 1.0,   green: 0.278, blue: 0.341)   // #FF4757
    static let warn     = Color(red: 1.0,   green: 0.647, blue: 0.0)     // #FFA500
    static let calm     = Color(white: 1, opacity: 0.38)

    // Text
    static let textPrimary   = Color.white.opacity(0.95)
    static let textSecondary = Color.white.opacity(0.64)
    static let textDim       = Color.white.opacity(0.44)

    static let pageInset: CGFloat = 24
    static let cardRadius: CGFloat = 18

    // Fonts
    static func wordmark() -> Font { .system(size: 13, weight: .medium, design: .monospaced) }
    static func title()    -> Font { .system(size: 20, weight: .bold) }
    static func heading()  -> Font { .system(size: 17, weight: .semibold) }
    static func body()     -> Font { .system(size: 14, weight: .regular) }
    static func caption()  -> Font { .system(size: 11, weight: .medium) }
    static func label()    -> Font { .system(size: 11, weight: .medium) }
    static func editorial(_ size: CGFloat, weight: Font.Weight = .light) -> Font {
        .system(size: size, weight: weight, design: .serif)
    }
    static func mono(_ size: CGFloat, weight: Font.Weight = .medium) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
}

// Shared details keep the six tabs and their sheets in the same visual family.
struct AriaWordmark: View {
    var body: some View {
        Text("A R I A")
            .font(AriaTheme.mono(11))
            .tracking(3)
            .foregroundStyle(AriaTheme.gold)
            .accessibilityLabel("ARIA")
    }
}

struct AriaSectionHeading: View {
    let title: String
    var detail: String? = nil

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title).font(AriaTheme.label()).foregroundStyle(AriaTheme.gold)
            Spacer(minLength: 8)
            if let detail {
                Text(detail).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                    .multilineTextAlignment(.trailing)
            }
        }
        .padding(.bottom, 12)
        .overlay(alignment: .bottom) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }
    }
}

private struct AriaSurface: ViewModifier {
    let radius: CGFloat

    func body(content: Content) -> some View {
        content.background {
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay {
                    RoundedRectangle(cornerRadius: radius, style: .continuous)
                        .strokeBorder(AriaTheme.hairline, lineWidth: 1)
                }
        }
    }
}

extension View {
    func ariaSurface(radius: CGFloat = AriaTheme.cardRadius) -> some View {
        modifier(AriaSurface(radius: radius))
    }
}

struct AriaPillButtonStyle: ButtonStyle {
    var prominent = false
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .padding(.horizontal, 16)
            .frame(minHeight: 44)
            .foregroundStyle(prominent ? AriaTheme.bg : AriaTheme.textPrimary)
            .background {
                RoundedRectangle(cornerRadius: 13, style: .continuous)
                    .fill(prominent ? AriaTheme.mint : AriaTheme.surface)
                    .overlay {
                        RoundedRectangle(cornerRadius: 13, style: .continuous)
                            .strokeBorder(prominent ? Color.clear : AriaTheme.hairline, lineWidth: 1)
                    }
            }
            .opacity(isEnabled ? (configuration.isPressed ? 0.72 : 1) : 0.4)
    }
}

// MARK: - Reusable Card

struct AriaCard<Content: View>: View {
    var padding: CGFloat = 16
    @ViewBuilder let content: () -> Content

    var body: some View {
        content()
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(padding)
            .ariaSurface()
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
            AriaWordmark()

            Spacer()

            if let trailingIcon {
                Button(action: { trailingAction?() }) {
                    Image(systemName: trailingIcon)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundColor(AriaTheme.textSecondary)
                        .frame(width: 44, height: 44)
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
