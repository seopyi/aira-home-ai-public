import SwiftUI

/// 홈의 밤 화면: 오늘 돌아보기 → 내일 기상 → 내일 챙길 것.
/// 새벽에 아직 안 잤으면 "오늘"은 전날, "내일"은 달력 오늘이다 (todayPlan·tomorrowPlan 날짜로 정해진다).
struct HomeNightSection: View {
    @ObservedObject var flow: HomeFlowModel
    @ObservedObject var todayPlan: DailyPlanViewModel
    @ObservedObject var tomorrowPlan: DailyPlanViewModel
    let doneEvents: [String]
    let tomorrowSnapshot: DayPlanResponse?
    let nextDayLabel: String      // "내일(12월 4일)"
    let moodDate: String?         // 새벽에 전날을 돌아볼 때 그 날짜
    let onChangeWake: () -> Void
    let onOpenSchedule: () -> Void
    @State private var showDone = false
    @State private var moving: String?

    private var todayItems: [DayPlanItem] { todayPlan.snapshot?.date == todayPlan.day ? todayPlan.snapshot?.items ?? [] : [] }
    private var doneTitles: [String] { doneEvents + todayItems.filter { $0.completedAt != nil }.map(\.title) }
    private var pending: [DayPlanItem] { todayItems.filter { $0.completedAt == nil } }

    private var recommendedWake: String? {
        ((flow.planning["sleep_plan"] as? [String: Any])?["recommended_wake_at"] as? String)
            .flatMap { ScheduleClock.parse($0) }.map(AriaClock.hhmm)
    }
    private var wakeClock: String? { tomorrowSnapshot?.wakeTime ?? recommendedWake }
    private var wakeLabel: String {
        if tomorrowSnapshot?.wakeTime != nil { return nextDayLabel + " 기상 · 맞춰 둠" }
        return nextDayLabel + (recommendedWake != nil ? " 기상 · ARIA 권장" : " 기상 · 아직 없음")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            review
            wake
            tomorrow.padding(.top, 22)
        }
    }

    // MARK: 오늘 돌아보기

    private var review: some View {
        VStack(alignment: .leading, spacing: 0) {
            AriaSectionLabel(
                title: "오늘 돌아보기",
                detail: doneTitles.isEmpty && pending.isEmpty ? nil : "\(doneTitles.count + pending.count)개 중 \(doneTitles.count)개",
                underline: true
            )
            if !doneTitles.isEmpty {
                Button { withAnimation(.easeOut(duration: 0.18)) { showDone.toggle() } } label: {
                    HStack(spacing: 12) {
                        AriaCheckCircle(done: true).frame(width: 26, height: 44)
                        Text(doneTitles.joined(separator: " · ")).font(.system(size: 15)).tracking(-0.1)
                            .foregroundStyle(Color.white.opacity(0.58)).lineLimit(1)
                        Spacer(minLength: 8)
                        Text("끝낸 \(doneTitles.count)").font(.system(size: 12)).monospacedDigit().foregroundStyle(Color.white.opacity(0.5))
                        Image(systemName: showDone ? "chevron.up" : "chevron.down")
                            .font(.system(size: 10, weight: .medium)).foregroundStyle(Color.white.opacity(0.3))
                    }
                    .frame(minHeight: 48).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("끝낸 일 \(doneTitles.count)개 " + (showDone ? "접기" : "펼치기"))
                if showDone {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(doneTitles.enumerated()), id: \.offset) { _, title in
                            Text(title).font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.7))
                                .frame(maxWidth: .infinity, minHeight: 30, alignment: .leading)
                        }
                    }
                    .padding(.leading, 38).padding(.bottom, 6)
                }
                hairline
            }
            ForEach(pending) { item in
                HStack(spacing: 12) {
                    Button { Task { await todayPlan.check(item); AriaHaptics.success() } } label: {
                        AriaCheckCircle(done: false).frame(width: 26, height: 44).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(item.title + " 완료로 표시")
                    Text(item.title).font(.system(size: 15, weight: .medium)).tracking(-0.1)
                        .foregroundStyle(AriaTheme.textPrimary).lineLimit(2)
                    Spacer(minLength: 8)
                    Button(moving == item.id ? "넘기는 중" : "내일로 넘기기") { Task { await move(item) } }
                        .buttonStyle(AriaTextActionStyle(primary: true))
                        .accessibilityIdentifier("night-move-" + item.id)
                }
                .frame(minHeight: 54)
                .disabled(todayPlan.busy || tomorrowPlan.busy || moving != nil)
                hairline
            }
            if doneTitles.isEmpty && pending.isEmpty {
                Text(todayPlan.loading ? "불러오는 중이에요." : "오늘은 적어둔 일정과 할 일이 없었어요.")
                    .font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
                    .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading)
                hairline
            }
            mood
        }
    }

    private var hairline: some View { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }

    private var mood: some View {
        let choices: [(label: String, score: Int)] = [("좋았어요", 8), ("보통", 5), ("힘들었어요", 3)]
        let current = flow.selfCondition.map { $0 >= 8 ? 8 : $0 >= 5 ? 5 : 3 }
        return HStack(spacing: 0) {
            Text("오늘 하루는").font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.58))
            Spacer(minLength: 8)
            ForEach(Array(choices.enumerated()), id: \.offset) { index, choice in
                if index > 0 { Rectangle().fill(Color.white.opacity(0.16)).frame(width: 1, height: 12) }
                Button(choice.label) { Task { await flow.recordMood(choice.score, date: moodDate) } }
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(current == choice.score ? AriaTheme.mint : Color.white.opacity(0.9))
                    .padding(.leading, 14).padding(.trailing, index == choices.count - 1 ? 0 : 14)
                    .frame(minHeight: 44).contentShape(Rectangle())
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(current == choice.score ? .isSelected : [])
                    .accessibilityIdentifier("night-mood-\(choice.score)")
            }
        }
        .frame(minHeight: 50)
        .disabled(flow.busy)
    }

    // MARK: 내일 기상

    private var wake: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(wakeLabel).font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.kindSleep)
                    Text(wakeClock ?? "--:--").font(.system(size: 40, weight: .ultraLight)).tracking(-1).monospacedDigit()
                        .foregroundStyle(wakeClock == nil ? Color.white.opacity(0.4) : AriaTheme.textPrimary)
                        .accessibilityIdentifier("night-wake")
                }
                Spacer(minLength: 8)
                Button(wakeClock == nil ? "정하기" : "바꾸기", action: onChangeWake)
                    .buttonStyle(AriaTextActionStyle(primary: wakeClock == nil))
                    .disabled(tomorrowSnapshot == nil)
            }
            if flow.sleepActive {
                Label("취침 기록 중이에요. 잘 자요.", systemImage: "moon")
                    .font(.system(size: 15, weight: .medium)).foregroundStyle(AriaTheme.kindSleep)
                    .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading).padding(.top, 6)
            } else {
                Button { Task { await sleepNow() } } label: {
                    Label(wakeClock == nil ? "지금 취침 기록하기" : "이 시각으로 맞추고 취침", systemImage: "moon")
                }
                .buttonStyle(AriaCapsuleStyle(large: true))
                .disabled(flow.busy || tomorrowPlan.busy)
                .padding(.top, 8)
                .accessibilityIdentifier("night-sleep")
            }
        }
        .padding(.top, 14)
        .overlay(alignment: .top) { Rectangle().fill(AriaTheme.rule).frame(height: 1) }
    }

    // MARK: 내일 챙길 것

    private var tomorrow: some View {
        let events = tomorrowSnapshot?.events ?? []
        let items = tomorrowSnapshot?.items ?? []
        return VStack(alignment: .leading, spacing: 0) {
            Button(action: onOpenSchedule) {
                AriaSectionLabel(title: nextDayLabel + " 챙길 것", detail: "일정 \(events.count) · 할 일 \(items.count) · 캘린더", underline: true)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint("캘린더 열기")
            ForEach(events) { event in
                HStack(spacing: 12) {
                    Image(systemName: "calendar").font(.system(size: 15, weight: .medium))
                        .foregroundStyle(AriaTheme.kindEvent).frame(width: 26)
                    VStack(alignment: .leading, spacing: 0) {
                        Text(event.title).font(.system(size: 15, weight: .medium)).tracking(-0.1)
                            .foregroundStyle(AriaTheme.textPrimary).lineLimit(1)
                        Text(DayDataTools.shortTime(event.startAt) ?? "종일").font(.system(size: 13)).monospacedDigit()
                            .foregroundStyle(Color.white.opacity(0.85))
                    }
                    Spacer(minLength: 0)
                }
                .frame(minHeight: 54)
                .accessibilityElement(children: .combine)
                hairline
            }
            ForEach(items) { item in
                HStack(spacing: 12) {
                    AriaCheckCircle(done: false).frame(width: 26, height: 44)
                    Text(item.title).font(.system(size: 15, weight: .medium)).tracking(-0.1)
                        .foregroundStyle(AriaTheme.textPrimary).lineLimit(2)
                    Spacer(minLength: 0)
                }
                .frame(minHeight: 48)
                if item.id != items.last?.id { hairline }
            }
            if events.isEmpty && items.isEmpty {
                Text(tomorrowSnapshot == nil ? "불러오는 중이에요." : "내일은 아직 비어 있어요. 아래에 적으면 내일 할 일로 담아요.")
                    .font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
                    .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading)
            }
        }
    }

    // MARK: 동작

    private func move(_ item: DayPlanItem) async {
        moving = item.id
        defer { moving = nil }
        // 서버에 옮기기가 없어 내일에 새로 넣은 뒤 오늘 것을 지운다.
        guard await tomorrowPlan.add(item.title, requestID: UUID()) else { return }
        await todayPlan.delete(item)
        AriaHaptics.success()
    }

    private func sleepNow() async {
        if let clock = wakeClock, tomorrowSnapshot?.wakeTime != clock {
            guard await tomorrowPlan.saveWake(enabled: true, time: clock) else {
                flow.message = "기상 시각을 저장하지 못했어요. " + (tomorrowPlan.error ?? "")
                return
            }
        }
        _ = await flow.startSleep()
    }
}
