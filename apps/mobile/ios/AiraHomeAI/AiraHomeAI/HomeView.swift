import SwiftUI

struct HomeView: View {
    @ObservedObject var vm: AriaViewModel
    var onOpenSchedule: () -> Void
    var onCapture: () -> Void
    @State private var showSettings = false

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    HomeEditorialHeader(onSettings: { showSettings = true })
                        .padding(.top, 8)

                    OrbStatusSection()
                        .padding(.top, 6)

                    HomeGreeting()
                        .padding(.horizontal, 28)
                        .padding(.top, 2)

                    HomeComposer(onCapture: onCapture)
                        .padding(.horizontal, 20)
                        .padding(.top, 14)

                    HomeKeptSection()
                        .padding(.horizontal, 22)
                        .padding(.top, 18)

                    HomeConversationSection()
                        .padding(.horizontal, 28)
                        .padding(.top, 26)

                    Spacer().frame(height: 110)
                }
            }
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .onAppear { vm.refreshTodayLine() }
    }
}

private struct HomeEditorialHeader: View {
    let onSettings: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("A R I A")
                .font(AriaTheme.label())
                .tracking(4)
                .foregroundColor(AriaTheme.gold)
            Spacer()
            HStack(spacing: 7) {
                Circle()
                    .fill(AriaTheme.mint)
                    .frame(width: 5, height: 5)
                    .shadow(color: AriaTheme.mint.opacity(0.9), radius: 8)
                Text("집에서 듣는 중")
                    .font(AriaTheme.mono(10))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.textDim)
            }
            Button(action: onSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundColor(AriaTheme.textSecondary)
                    .frame(width: 30, height: 30)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 28)
        .padding(.bottom, 4)
    }
}

private struct OrbStatusSection: View {
    var body: some View {
        ZStack(alignment: .bottom) {
            AriaPresenceOrb(diameter: 190, calm: true)
                .frame(maxWidth: .infinity)
            Text("대기 중")
                .font(AriaTheme.mono(10))
                .tracking(1.4)
                .foregroundColor(AriaTheme.mint.opacity(0.62))
                .padding(.bottom, 10)
        }
        .frame(height: 210)
    }
}

private struct HomeGreeting: View {
    var body: some View {
        VStack(spacing: 10) {
            Text("안녕, 진.")
                .font(AriaTheme.editorial(34))
                .foregroundColor(AriaTheme.textPrimary)
            Text("오늘 14번 너랑 얘기했어.\n그 중에 네 가지를 기억해뒀어.")
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.textSecondary)
                .multilineTextAlignment(.center)
                .lineSpacing(5)
        }
        .frame(maxWidth: .infinity)
    }
}

private struct HomeComposer: View {
    let onCapture: () -> Void

    var body: some View {
        HStack(spacing: 14) {
            Text("ARIA에게 한 줄 남기기…")
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.textDim)
            Spacer()
            Rectangle()
                .fill(AriaTheme.hairline)
                .frame(width: 1, height: 16)
            Button(action: onCapture) {
                Image(systemName: "mic")
                    .font(.system(size: 16, weight: .medium))
                    .foregroundColor(AriaTheme.mint)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 20)
        .frame(height: 52)
        .background(
            Capsule()
                .fill(AriaTheme.bg.opacity(0.88))
                .overlay(Capsule().strokeBorder(AriaTheme.hairline.opacity(1.5), lineWidth: 1))
                .shadow(color: .black.opacity(0.35), radius: 20, x: 0, y: 8)
        )
    }
}

private struct HomeKeptSection: View {
    private let items: [(String, String, String, Color)] = [
        ("기상 확인", "08:12", "카메라로 일어나신 거 확인했어. 백업 알람은 꺼뒀어.", AriaTheme.mint),
        ("기억", "11:40", "화요일엔 콜드브루를 좋아한다고 기억해뒀어.", AriaTheme.gold),
        ("일정 이동", "15:02", "치과 약속을 목요일에서 금요일 오전 10시 30분으로 옮겼어.", AriaTheme.rose),
        ("내일 브리핑", "19:46", "미팅 하나, 알람 없음, 오후 5시에 약한 비.", AriaTheme.mint)
    ]

    var body: some View {
        VStack(spacing: 12) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                HomeKeptCard(title: item.0, time: item.1, message: item.2, tint: item.3)
            }
        }
    }
}

private struct HomeKeptCard: View {
    let title: String
    let time: String
    let message: String
    let tint: Color

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Circle()
                .fill(tint)
                .frame(width: 8, height: 8)
                .shadow(color: tint.opacity(0.75), radius: 8)
                .padding(.top, 6)
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline) {
                    Text(title)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundColor(AriaTheme.textPrimary)
                    Spacer()
                    Text(time)
                        .font(AriaTheme.mono(10))
                        .tracking(0.8)
                        .foregroundColor(AriaTheme.textDim)
                }
                Text(message)
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 16)
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}

private struct HomeConversationSection: View {
    private let messages: [(String, String, Bool)] = [
        ("나", "아리아, 내일 일정 있어?", false),
        ("ARIA", "하나 있어요 — 오전 10시 30분에 치과. 그리고 비 와요, 우산 챙기세요.", false),
        ("나", "치과 끝나고 점심 어딘가 좋겠다", false),
        ("ARIA", "집 근처에 새로 생긴 곳 두 군데 있어요. 보여드릴까요?", true)
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Text("최근 대화")
                    .font(AriaTheme.label())
                    .tracking(1.6)
                    .foregroundColor(AriaTheme.textDim)
                Rectangle()
                    .fill(AriaTheme.hairline)
                    .frame(height: 1)
                Text("전체 보기")
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.textDim)
            }
            ForEach(Array(messages.enumerated()), id: \.offset) { _, message in
                VStack(alignment: .leading, spacing: 4) {
                    Text(message.0)
                        .font(AriaTheme.label())
                        .tracking(1.2)
                        .foregroundColor(message.0 == "ARIA" ? AriaTheme.mint : AriaTheme.textDim)
                    Text(message.1)
                        .font(message.2 ? AriaTheme.editorial(15) : .system(size: 15))
                        .foregroundColor(message.2 ? AriaTheme.textSecondary : AriaTheme.textPrimary)
                        .lineSpacing(5)
                }
                .padding(.leading, message.0 == "ARIA" ? 16 : 0)
            }
        }
    }
}
