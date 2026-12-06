import SwiftUI

// MARK: - 서버 응답 (GET /api/notes/{key}/schedule)

struct MemoScheduleCandidate: Decodable, Equatable {
    struct Linked: Decodable, Equatable {
        let kind: String
        let id: String
        let title: String
        let lineText: String?   // status가 changed일 때 옛 줄 글. [다시 반영]에 그대로 돌려보낸다.

        enum CodingKeys: String, CodingKey { case kind, id, title, lineText = "line_text" }
    }

    struct Conflict: Decodable, Equatable {
        let id: String
        let title: String
        let startAt: String

        enum CodingKeys: String, CodingKey { case id, title, startAt = "start_at" }
    }

    let line: Int
    let text: String
    let kind: String          // event | task
    let title: String
    let startAt: String?
    let endAt: String?
    let dueAt: String?
    let hasTime: Bool
    let status: String        // new | linked | changed
    let linked: Linked?
    let conflicts: [Conflict]
    let duplicate: Bool

    enum CodingKeys: String, CodingKey {
        case line, text, kind, title, status, linked, conflicts, duplicate
        case startAt = "start_at", endAt = "end_at", dueAt = "due_at", hasTime = "has_time"
    }
}

struct MemoSchedulePreview: Decodable {
    let key: String
    let version: Int
    let candidates: [MemoScheduleCandidate]
}

struct MemoScheduleApplyResult: Decodable {
    struct Row: Decodable { let text: String; let reason: String? }
    let created: [Row]
    let updated: [Row]
    let skipped: [Row]

    var summary: String {
        var parts: [String] = []
        if !created.isEmpty { parts.append("\(created.count)개 등록했어요.") }
        if !updated.isEmpty { parts.append("\(updated.count)개 다시 반영했어요.") }
        if !skipped.isEmpty { parts.append("\(skipped.count)개는 이미 있거나 메모가 바뀌어 건너뛰었어요.") }
        return parts.isEmpty ? "등록한 것이 없어요." : parts.joined(separator: " ")
    }
}

// MARK: - 확인 화면에서 고치는 값

/// 후보 한 줄을 확인 화면에서 고칠 수 있게 펼친 값. 등록할 때 서버 형식으로 다시 접는다.
struct MemoScheduleDraft: Identifiable, Equatable {
    enum Kind: String { case event, task }

    let line: Int
    let text: String
    let status: String
    let linkedTitle: String?
    let replace: String?
    let warnings: [String]
    var selected: Bool
    var kind: Kind
    var title: String
    var start: Date
    var end: Date
    var hasDue: Bool

    var id: String { "\(line):\(text)" }
    var alreadyLinked: Bool { status == "linked" }

    init(_ candidate: MemoScheduleCandidate, now: Date = Date()) {
        line = candidate.line
        text = candidate.text
        status = candidate.status
        linkedTitle = candidate.linked?.title
        replace = candidate.status == "changed" ? candidate.linked?.lineText : nil
        // 이미 등록한 줄은 처음부터 빼 두고, 새 줄과 바뀐 줄만 고른 상태로 연다.
        selected = candidate.status != "linked"
        kind = Kind(rawValue: candidate.kind) ?? .task
        title = candidate.title
        let parsedStart = candidate.startAt.flatMap { ScheduleClock.parse($0) }
        start = parsedStart ?? ScheduleClock.calendar.date(bySettingHour: 9, minute: 0, second: 0, of: now) ?? now
        end = candidate.endAt.flatMap { ScheduleClock.parse($0) } ?? start.addingTimeInterval(3600)
        hasDue = candidate.dueAt != nil
        var notes: [String] = []
        if candidate.duplicate { notes.append("같은 날 같은 제목 일정이 이미 있어요.") }
        let others = candidate.conflicts.map(\.title).filter { !$0.isEmpty }
        if !others.isEmpty { notes.append("시간이 겹쳐요: " + others.prefix(3).joined(separator: ", ")) }
        warnings = notes
    }

    var canSubmit: Bool {
        !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && (kind == .task || end > start)
    }

    /// POST /api/notes/{key}/schedule 의 items 한 칸.
    func payload() -> [String: Any] {
        var body: [String: Any] = [
            "line": line, "text": text, "kind": kind.rawValue,
            "title": title.trimmingCharacters(in: .whitespacesAndNewlines),
        ]
        if kind == .event {
            body["start_at"] = ScheduleClock.string(start)
            body["end_at"] = ScheduleClock.string(end)
        } else if hasDue {
            body["due_at"] = ScheduleClock.string(start)
        }
        if let replace { body["replace"] = replace }
        return body
    }
}

// MARK: - 확인 화면

/// 메모 한 장에서 날짜가 있는 줄을 보여 주고, 고른 것만 일정·할 일로 등록한다. 메모 글은 바꾸지 않는다.
struct MemoScheduleSheet: View {
    let noteKey: String
    let noteName: String
    var onDone: (String) -> Void = { _ in }

    @Environment(\.dismiss) private var dismiss
    @State private var drafts: [MemoScheduleDraft] = []
    @State private var loading = true
    @State private var busy = false
    @State private var message: String?
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)

    private var chosen: [MemoScheduleDraft] { drafts.filter(\.selected) }

    var body: some View {
        NavigationStack {
            List {
                if loading {
                    ProgressView().frame(maxWidth: .infinity)
                } else if drafts.isEmpty {
                    Text(message ?? "\(noteName)에 날짜나 시간이 적힌 줄이 없어요.")
                        .foregroundStyle(AriaTheme.textSecondary)
                        .accessibilityIdentifier("memo-schedule-empty")
                } else {
                    Section {
                        ForEach($drafts) { $draft in row($draft) }
                    } footer: {
                        Text(message ?? "고른 줄만 등록해요. 메모 글은 그대로 둬요.")
                            .accessibilityIdentifier("memo-schedule-status")
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(AriaTheme.bg)
            .navigationTitle("일정으로 등록")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("닫기") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(chosen.isEmpty ? "등록" : "\(chosen.count)개 등록") { Task { await apply() } }
                        .disabled(chosen.isEmpty || busy || !chosen.allSatisfy(\.canSubmit))
                        .accessibilityIdentifier("memo-schedule-apply")
                }
            }
        }
        .tint(AriaTheme.mint)
        .task { await load() }
    }

    @ViewBuilder
    private func row(_ draft: Binding<MemoScheduleDraft>) -> some View {
        let value = draft.wrappedValue
        VStack(alignment: .leading, spacing: 10) {
            Toggle(isOn: draft.selected) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(value.text)
                        .font(.subheadline)
                        .foregroundStyle(AriaTheme.textPrimary)
                    Text(stateLine(value))
                        .font(.caption)
                        .foregroundStyle(value.status == "new" ? AriaTheme.textSecondary : AriaTheme.amber)
                }
            }
            .accessibilityIdentifier("memo-schedule-line-\(value.line)")
            if value.selected {
                Picker("종류", selection: draft.kind) {
                    Text("일정").tag(MemoScheduleDraft.Kind.event)
                    Text("할 일").tag(MemoScheduleDraft.Kind.task)
                }
                .pickerStyle(.segmented)
                TextField("제목", text: draft.title)
                    .foregroundStyle(AriaTheme.textPrimary)
                if value.kind == .event {
                    DatePicker("시작", selection: draft.start)
                    DatePicker("끝", selection: draft.end, in: value.start...)
                } else {
                    Toggle("마감 있음", isOn: draft.hasDue)
                    if value.hasDue { DatePicker("마감", selection: draft.start) }
                }
                ForEach(value.warnings, id: \.self) { warning in
                    Label(warning, systemImage: "exclamationmark.triangle")
                        .font(.caption)
                        .foregroundStyle(AriaTheme.amber)
                }
            }
        }
        .padding(.vertical, 4)
        .listRowBackground(Color.clear)
    }

    private func stateLine(_ draft: MemoScheduleDraft) -> String {
        switch draft.status {
        case "linked": return "\(draft.line)번째 줄 · 이미 등록함" + (draft.linkedTitle.map { " (\($0))" } ?? "")
        case "changed": return "\(draft.line)번째 줄 · 글이 바뀜 → '\(draft.linkedTitle ?? "")'을 고쳐요"
        default: return "\(draft.line)번째 줄"
        }
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            let preview = try await api.memoSchedulePreview(key: noteKey)
            drafts = preview.candidates.map { MemoScheduleDraft($0) }
        } catch {
            message = "후보를 불러오지 못했어요. 서버 연결을 확인해 주세요."
        }
    }

    private func apply() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            let result = try await api.applyMemoSchedule(key: noteKey, items: chosen.map { $0.payload() })
            AriaHaptics.success()
            onDone(result.summary)
            dismiss()
        } catch {
            message = "등록하지 못했어요. \(error.localizedDescription)"
            AriaHaptics.error()
        }
    }
}
