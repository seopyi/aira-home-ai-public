import SwiftUI

private enum ScheduleTab: String, CaseIterable {
    case timeline = "타임라인"
    case tasks    = "할 일"
    case alarms   = "알람"
}

struct ScheduleView: View {
    @StateObject private var vm = DayViewModel()
    @State private var tab: ScheduleTab = .timeline
    @State private var showAddTask = false
    @State private var newTaskText = ""

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            AriaTheme.bg.ignoresSafeArea()

            VStack(spacing: 0) {
                // Header
                VStack(alignment: .leading, spacing: 6) {
                    Text("스케줄")
                        .font(AriaTheme.title())
                        .foregroundColor(AriaTheme.textPrimary)

                    Text(Date(), format: .dateTime.year().month().day().weekday())
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.textSecondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 22)
                .padding(.top, 20)
                .padding(.bottom, 16)

                // Segmented tab
                HStack(spacing: 0) {
                    ForEach(ScheduleTab.allCases, id: \.self) { t in
                        Button(action: { withAnimation(.easeInOut(duration: 0.2)) { tab = t } }) {
                            Text(t.rawValue)
                                .font(.system(size: 14, weight: tab == t ? .semibold : .regular))
                                .foregroundColor(tab == t ? AriaTheme.textPrimary : AriaTheme.textSecondary)
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 10)
                                .background(
                                    tab == t ?
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .fill(AriaTheme.surface2) : nil
                                )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(4)
                .background(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(AriaTheme.surface)
                )
                .padding(.horizontal, 22)
                .padding(.bottom, 16)

                // Content
                ScrollView(showsIndicators: false) {
                    if tab == .timeline {
                        TimelineSection(state: vm.dayState)
                            .padding(.horizontal, 22)
                    } else if tab == .tasks {
                        TasksSection(vm: vm, onAddTask: { showAddTask = true })
                            .padding(.horizontal, 22)
                    } else {
                        AlarmsSection()
                            .padding(.horizontal, 22)
                    }
                    Spacer().frame(height: 100)
                }
            }

            // Add button
            if tab == .tasks {
                Button(action: { showAddTask = true }) {
                    Image(systemName: "plus")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundColor(.black)
                        .frame(width: 52, height: 52)
                        .background(Circle().fill(AriaTheme.mint))
                }
                .padding(.trailing, 22)
                .padding(.bottom, 32)
            }
        }
        .sheet(isPresented: $showAddTask) {
            AddTaskSheet(text: $newTaskText, onSave: { text in
                Task { try? await AriaAPI(baseUrl: AppSettings.shared.serverUrl).createTask(["title": text, "user_id": "default"]) }
                newTaskText = ""
                showAddTask = false
                vm.loadDay(vm.selectedDate)
            })
            .presentationDetents([.height(260)])
        }
        .onAppear { vm.loadDay(vm.selectedDate) }
    }
}

// MARK: - Timeline

private struct TimelineSection: View {
    let state: DayViewModel.DayState

    var body: some View {
        switch state {
        case .idle, .loading:
            LoadingRow()
        case .error(let msg):
            ErrorRow(message: msg)
        case .success(let events, _):
            if events.isEmpty {
                EmptyState(
                    icon: "calendar",
                    title: "오늘 일정이 없어요",
                    subtitle: "여유로운 하루예요."
                )
                .padding(.top, 60)
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(events.enumerated()), id: \.offset) { idx, ev in
                        TimelineEventRow(event: ev, isLast: idx == events.count - 1)
                    }
                }
            }
        }
    }
}

private struct TimelineEventRow: View {
    let event: [String: Any]
    let isLast: Bool

    var title:     String { event["title"]    as? String ?? "" }
    var timeLabel: String { (event["start_at"] as? String).map { String($0.dropFirst(11).prefix(5)) } ?? "" }
    var startAt:   String { (event["start_at"] as? String).map { String($0.prefix(16)) } ?? "" }
    var endAt:     String { (event["end_at"]   as? String).map { String($0.prefix(16)) } ?? "" }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            // Time
            Text(timeLabel)
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundColor(AriaTheme.textSecondary)
                .frame(width: 44, alignment: .trailing)

            // Line + dot
            VStack(spacing: 0) {
                Circle()
                    .fill(AriaTheme.mint)
                    .frame(width: 8, height: 8)
                    .padding(.top, 5)
                if !isLast {
                    Rectangle()
                        .fill(Color.white.opacity(0.1))
                        .frame(width: 1)
                        .frame(maxHeight: .infinity)
                }
            }
            .frame(width: 28)

            // Card
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(AriaTheme.heading())
                    .foregroundColor(AriaTheme.textPrimary)
                if !startAt.isEmpty {
                    Text("\(startAt) ~ \(endAt)")
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.textSecondary)
                }
            }
            .padding(.leading, 8)
            .padding(.bottom, 28)
        }
    }
}

// MARK: - Tasks

private struct TasksSection: View {
    @ObservedObject var vm: DayViewModel
    let onAddTask: () -> Void

    var tasks: [[String: Any]] {
        if case .success(_, let summary) = vm.dayState {
            return (summary?["tasks"] as? [[String: Any]]) ?? []
        }
        return []
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if tasks.isEmpty {
                EmptyState(
                    icon: "checkmark.circle",
                    title: "할 일이 없어요",
                    subtitle: "+ 버튼으로 추가해보세요."
                )
                .padding(.top, 60)
            } else {
                ForEach(Array(tasks.enumerated()), id: \.offset) { _, task in
                    TaskRow(task: task, onComplete: {
                        if let id = task["id"] as? String {
                            Task { try? await AriaAPI(baseUrl: AppSettings.shared.serverUrl).completeTask(id) }
                        }
                    })
                }
            }
        }
    }
}

private struct TaskRow: View {
    let task: [String: Any]
    let onComplete: () -> Void
    @State private var done = false

    var title: String { task["title"] as? String ?? "" }

    var body: some View {
        HStack(spacing: 14) {
            Button(action: {
                withAnimation(.easeOut(duration: 0.2)) { done = true }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { onComplete() }
            }) {
                Image(systemName: done ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 20))
                    .foregroundColor(done ? AriaTheme.mint : AriaTheme.textDim)
            }
            .buttonStyle(.plain)

            Text(title)
                .font(AriaTheme.body())
                .foregroundColor(done ? AriaTheme.textDim : AriaTheme.textPrimary)
                .strikethrough(done, color: AriaTheme.textDim)

            Spacer()
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.surface)
        )
    }
}

// MARK: - Add task sheet

private struct AddTaskSheet: View {
    @Binding var text: String
    let onSave: (String) -> Void
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Text("할 일 추가")
                .font(AriaTheme.heading())
                .foregroundColor(AriaTheme.textPrimary)

            TextField("뭘 해야 하나요?", text: $text)
                .font(AriaTheme.body())
                .foregroundColor(AriaTheme.textPrimary)
                .padding(16)
                .background(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(AriaTheme.surface)
                )
                .focused($focused)

            Button(action: {
                let t = text.trimmingCharacters(in: .whitespaces)
                if !t.isEmpty { onSave(t) }
            }) {
                Text("저장")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundColor(.black)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 14)
                    .background(Capsule().fill(AriaTheme.mint))
            }
            .buttonStyle(.plain)
        }
        .padding(24)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(red: 0.1, green: 0.1, blue: 0.1).ignoresSafeArea())
        .onAppear { focused = true }
    }
}

// MARK: - Alarms

private struct AlarmsSection: View {
    @StateObject private var vm = AlarmsViewModel()

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            switch vm.state {
            case .loading:
                LoadingRow()
            case .error(let msg):
                ErrorRow(message: msg)
            case .ready:
                if vm.alarms.isEmpty {
                    EmptyState(
                        icon: "bell.slash",
                        title: "대기 중인 알람이 없어요",
                        subtitle: "ARIA에게 알람을 설정해달라고 말해보세요."
                    )
                    .padding(.top, 60)
                } else {
                    ForEach(vm.alarms, id: \.id) { alarm in
                        AlarmRow(alarm: alarm) { vm.delete(alarm) }
                    }
                }
            }
        }
        .onAppear { vm.load() }
    }
}

private struct AlarmRow: View {
    let alarm: AlarmItem
    let onDelete: () -> Void
    @State private var showConfirm = false

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: "bell.fill")
                .font(.system(size: 16))
                .foregroundColor(AriaTheme.mint)
                .frame(width: 28)

            VStack(alignment: .leading, spacing: 3) {
                Text(alarm.title)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                Text(alarm.triggerAt)
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textSecondary)
            }
            Spacer()
            Button(action: { showConfirm = true }) {
                Image(systemName: "xmark")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundColor(AriaTheme.textDim)
            }
            .buttonStyle(.plain)
            .confirmationDialog("이 알람을 삭제할까요?", isPresented: $showConfirm) {
                Button("삭제", role: .destructive) { onDelete() }
                Button("취소", role: .cancel) {}
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.surface)
        )
    }
}

struct AlarmItem: Identifiable {
    let id: String
    let title: String
    let triggerAt: String
}

@MainActor
class AlarmsViewModel: ObservableObject {
    enum State { case loading, ready, error(String) }
    @Published var alarms: [AlarmItem] = []
    @Published var state: State = .loading

    private var api: AriaAPI { AriaAPI(baseUrl: AppSettings.shared.serverUrl) }

    func load() {
        state = .loading
        Task {
            do {
                let rows = try await api.listAlarms()
                let f = DateFormatter()
                f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
                let out = DateFormatter()
                out.dateFormat = "M/d HH:mm"
                alarms = rows.compactMap { row -> AlarmItem? in
                    guard let id = row["id"] as? String else { return nil }
                    let title = row["title"] as? String ?? "알람"
                    let raw = (row["trigger_at"] as? String ?? "")
                    let display = f.date(from: String(raw.prefix(19))).map { out.string(from: $0) } ?? raw
                    return AlarmItem(id: id, title: title, triggerAt: display)
                }
                state = .ready
            } catch {
                state = .error(error.localizedDescription)
            }
        }
    }

    func delete(_ alarm: AlarmItem) {
        Task {
            try? await api.deleteAlarm(alarm.id)
            alarms.removeAll { $0.id == alarm.id }
        }
    }
}

// MARK: - Shared helpers

struct EmptyState: View {
    let icon: String
    let title: String
    let subtitle: String

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 36, weight: .light))
                .foregroundColor(AriaTheme.textDim)
            Text(title)
                .font(AriaTheme.heading())
                .foregroundColor(AriaTheme.textSecondary)
            Text(subtitle)
                .font(AriaTheme.caption())
                .foregroundColor(AriaTheme.textDim)
        }
        .frame(maxWidth: .infinity)
        .multilineTextAlignment(.center)
    }
}

struct LoadingRow: View {
    var body: some View {
        HStack(spacing: 10) {
            ProgressView().tint(AriaTheme.mint)
            Text("불러오는 중이에요...")
                .font(AriaTheme.body())
                .foregroundColor(AriaTheme.textSecondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 24)
    }
}

struct ErrorRow: View {
    let message: String

    var body: some View {
        Text(message)
            .font(AriaTheme.body())
            .foregroundColor(AriaTheme.urgent.opacity(0.8))
            .padding(.top, 24)
    }
}
