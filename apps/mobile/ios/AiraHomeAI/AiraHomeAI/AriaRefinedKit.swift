import SwiftUI

// 홈·메모·캘린더가 같이 쓰는 부품. 상자 대신 가는 선과 여백으로 구분하고,
// 민트는 "지금"과 누를 수 있는 것에만 쓴다.

struct AriaHeaderBar<Center: View>: View {
    let onSettings: () -> Void
    @ViewBuilder var center: () -> Center

    var body: some View {
        HStack(spacing: 8) {
            AriaWordmark()
            Spacer(minLength: 8)
            center()
            Button(action: onSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 17, weight: .regular))
                    .foregroundStyle(Color.white.opacity(0.7))
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("설정")
            .accessibilityIdentifier("open-settings")
        }
        .padding(.leading, AriaTheme.pageInset)
        .padding(.trailing, 10)
        .frame(height: 54)
    }
}

extension AriaHeaderBar where Center == EmptyView {
    init(onSettings: @escaping () -> Void) {
        self.init(onSettings: onSettings) { EmptyView() }
    }
}

extension View {
    /// 탭 화면의 머리줄·아래 입력창(safeAreaInset)에 붙인다. 숨겨 둔 탭에서는 자리만 차지하고
    /// 화면 읽기와 터치에서 빠진다. 바깥에서 건 accessibilityHidden은 이 영역에 닿지 않는다.
    @ViewBuilder func ariaInset(active: Bool) -> some View {
        if active { self } else { self.hidden() }
    }
}

struct AriaSmallOrb: View {
    var diameter: CGFloat = 64
    var active = false
    @State private var breathing = false

    var body: some View {
        ZStack {
            Circle().fill(
                RadialGradient(
                    stops: [
                        .init(color: AriaTheme.mint.opacity(0.62), location: 0),
                        .init(color: AriaTheme.mint.opacity(0.28), location: 0.26),
                        .init(color: AriaTheme.mint.opacity(0.09), location: 0.52),
                        .init(color: AriaTheme.mint.opacity(0), location: 0.70)
                    ],
                    center: .center, startRadius: 0, endRadius: diameter / 2
                )
            )
            .scaleEffect(breathing ? 1.06 : 0.94)
            Circle()
                .fill(Color(red: 0.435, green: 0.961, blue: 0.886))
                .frame(width: max(5, diameter * 0.11), height: max(5, diameter * 0.11))
        }
        .frame(width: diameter, height: diameter)
        .accessibilityHidden(true)
        .onAppear {
            withAnimation(.easeInOut(duration: active ? 1.4 : 3.2).repeatForever(autoreverses: true)) { breathing = true }
        }
    }
}

struct AriaSectionLabel: View {
    let title: String
    var detail: String? = nil
    var color: Color = AriaTheme.gold
    var underline = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(color)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 8)
            if let detail {
                Text(detail).font(.system(size: 12)).monospacedDigit()
                    .foregroundStyle(Color.white.opacity(0.55)).lineLimit(1)
            }
        }
        .padding(.bottom, underline ? 8 : 0)
        .overlay(alignment: .bottom) {
            if underline { Rectangle().fill(AriaTheme.rule).frame(height: 1) }
        }
    }
}

struct AriaCheckCircle: View {
    let done: Bool
    var color: Color = AriaTheme.kindTodo
    var size: CGFloat = 20

    var body: some View {
        ZStack {
            if done {
                Circle().fill(color)
                Image(systemName: "checkmark").font(.system(size: size * 0.5, weight: .bold)).foregroundStyle(AriaTheme.bg)
            } else {
                Circle().strokeBorder(Color.white.opacity(0.4), lineWidth: 1.5)
            }
        }
        .frame(width: size, height: size)
    }
}

/// 상자 없는 글자 버튼. 첫 번째(주요) 동작만 민트.
struct AriaTextActionStyle: ButtonStyle {
    var primary = false
    var tint: Color? = nil
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: primary ? .semibold : .medium))
            .foregroundStyle(tint ?? (primary ? AriaTheme.mint : Color.white.opacity(0.6)))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
            .opacity(isEnabled ? (configuration.isPressed ? 0.6 : 1) : 0.35)
    }
}

/// 화면마다 하나만 쓰는 채운 민트 캡슐.
struct AriaCapsuleStyle: ButtonStyle {
    var large = false
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: large ? 15 : 13, weight: .semibold))
            .foregroundStyle(AriaTheme.ink)
            .padding(.horizontal, large ? 20 : 16)
            .frame(maxWidth: large ? .infinity : nil)
            .frame(height: large ? 48 : 32)
            .background(Capsule().fill(AriaTheme.mint))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
            .opacity(isEnabled ? (configuration.isPressed ? 0.75 : 1) : 0.4)
    }
}

struct AriaSendGlyph: View {
    let enabled: Bool
    var busy = false

    var body: some View {
        ZStack {
            Circle().fill(enabled ? AriaTheme.mint : Color.white.opacity(0.1)).frame(width: 32, height: 32)
            if busy {
                ProgressView().tint(AriaTheme.mint).scaleEffect(0.75)
            } else {
                Image(systemName: "arrow.up").font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(enabled ? AriaTheme.ink : Color.white.opacity(0.6))
            }
        }
        .frame(width: 44, height: 44)
        .contentShape(Rectangle())
    }
}

/// 화면 아래에 붙는 한 줄 입력. 위쪽 가는 선 하나로만 구분한다.
struct AriaComposerBar: View {
    @Binding var text: String
    let placeholder: String
    var isSending = false
    var isActive = true
    var inputID = "assistant-input"
    var sendID = "assistant-send"
    var note: String? = nil
    let onSend: () -> Void
    @FocusState private var focused: Bool

    private var canSend: Bool {
        !isSending && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Rectangle().fill(AriaTheme.rule).frame(height: 1)
            if let note, !note.isEmpty {
                Text(note).font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.7))
                    .lineLimit(3).fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, AriaTheme.pageInset).padding(.trailing, 18).padding(.top, 10)
            }
            HStack(alignment: .center, spacing: 4) {
                TextField(placeholder, text: $text, axis: .vertical)
                    .lineLimit(1...4)
                    .font(.system(size: 15))
                    .foregroundStyle(AriaTheme.textPrimary)
                    .tint(AriaTheme.mint)
                    .focused($focused)
                    .disabled(isSending)
                    .padding(.vertical, 12)
                    .accessibilityIdentifier(inputID)
                Button {
                    focused = false
                    onSend()
                } label: { AriaSendGlyph(enabled: canSend, busy: isSending) }
                .buttonStyle(.plain)
                .disabled(!canSend)
                .accessibilityLabel("보내기")
                .accessibilityIdentifier(sendID)
            }
            .padding(.leading, AriaTheme.pageInset)
            .padding(.trailing, 12)
            .frame(minHeight: 52)
        }
        .background(AriaTheme.bg)
        .onChange(of: isActive) { _, active in if !active { focused = false } }
    }
}

/// 밑줄로 고른 것을 보여주는 글자 탭 (메모 거르기, 캘린더 추가 종류).
struct AriaUnderlineTab: View {
    let label: String
    var count: Int? = nil
    var dot: Color? = nil
    let selected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let dot { Circle().fill(dot).frame(width: 6, height: 6) }
                Text(label).font(.system(size: 13, weight: .semibold))
                if let count {
                    Text("\(count)").font(.system(size: 12, weight: .medium)).monospacedDigit().opacity(0.6)
                }
            }
            .foregroundStyle(selected ? AriaTheme.textPrimary : Color.white.opacity(0.5))
            .frame(height: 30)
            .overlay(alignment: .bottom) {
                if selected { Rectangle().fill(AriaTheme.mint).frame(height: 1.5) }
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// 펼친 줄의 "이름 — 값" 한 줄.
struct AriaFactRow: View {
    let key: String
    let value: String

    var body: some View {
        HStack(spacing: 12) {
            Text(key).foregroundStyle(Color.white.opacity(0.55))
            Spacer(minLength: 8)
            Text(value).fontWeight(.medium).foregroundStyle(AriaTheme.textPrimary)
                .multilineTextAlignment(.trailing)
        }
        .font(.system(size: 13)).monospacedDigit()
        .frame(minHeight: 30)
        .overlay(alignment: .top) { Rectangle().fill(Color.white.opacity(0.08)).frame(height: 1) }
    }
}

/// 가로로 흘리다가 넘치면 다음 줄로 내리는 배치 (홈의 할 일 줄).
struct AriaFlowLayout: Layout {
    var spacing: CGFloat = 18
    var lineSpacing: CGFloat = 0

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, lineHeight: CGFloat = 0, maxX: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.init(width: width, height: nil))
            if x > 0, x + size.width > width { x = 0; y += lineHeight + lineSpacing; lineHeight = 0 }
            x += size.width + spacing
            lineHeight = max(lineHeight, size.height)
            maxX = max(maxX, x - spacing)
        }
        return CGSize(width: proposal.width ?? maxX, height: y + lineHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, lineHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.init(width: bounds.width, height: nil))
            if x > bounds.minX, x + size.width > bounds.maxX { x = bounds.minX; y += lineHeight + lineSpacing; lineHeight = 0 }
            view.place(at: CGPoint(x: x, y: y), proposal: .init(width: min(size.width, bounds.width), height: size.height))
            x += size.width + spacing
            lineHeight = max(lineHeight, size.height)
        }
    }
}

enum AriaClock {
    /// 분 단위 길이를 "45분", "1시간 20분"으로.
    static func duration(_ minutes: Int) -> String {
        let value = max(minutes, 0)
        if value < 60 { return "\(value)분" }
        return value % 60 == 0 ? "\(value / 60)시간" : "\(value / 60)시간 \(value % 60)분"
    }

    static func hhmm(_ date: Date) -> String { GoalReminderClock.format(date, pattern: "HH:mm") }

    static func minuteOfDay(_ date: Date) -> Int {
        let parts = ScheduleClock.calendar.dateComponents([.hour, .minute], from: date)
        return (parts.hour ?? 0) * 60 + (parts.minute ?? 0)
    }

    static func fullDay(_ date: Date) -> String { GoalReminderClock.format(date, pattern: "M월 d일 EEEE") }
}
