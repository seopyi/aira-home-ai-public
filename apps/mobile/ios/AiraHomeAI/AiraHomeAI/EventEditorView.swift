import SwiftUI

enum ScheduleClock {
    static let timeZone = TimeZone(identifier: "Asia/Seoul")!
    static var calendar: Calendar {
        var value = Calendar(identifier: .gregorian)
        value.timeZone = timeZone
        return value
    }

    static func parse(_ value: String) -> Date? {
        if value.range(of: #"(Z|[+-]\d{2}:\d{2})$"#, options: .regularExpression) != nil {
            let iso = ISO8601DateFormatter()
            iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            return iso.date(from: value) ?? ISO8601DateFormatter().date(from: value)
        }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        for format in ["yyyy-MM-dd'T'HH:mm:ss.SSSSSS", "yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm"] {
            formatter.dateFormat = format
            if let date = formatter.date(from: value) { return date }
        }
        return ISO8601DateFormatter().date(from: value)
    }

    static func string(_ value: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return formatter.string(from: value)
    }
}

struct ScheduleEvent: Identifiable {
    let id: String
    let title: String
    let start: Date
    let end: Date
    let location: String
    let note: String
    let isAllDay: Bool

    init?(dictionary: [String: Any]) {
        guard let id = dictionary["id"] as? String,
              let title = dictionary["title"] as? String,
              let startText = dictionary["start_at"] as? String,
              let endText = dictionary["end_at"] as? String,
              let start = ScheduleClock.parse(startText),
              let end = ScheduleClock.parse(endText) else { return nil }
        self.id = id
        self.title = title
        self.start = start
        self.end = end
        self.location = dictionary["location"] as? String ?? ""
        self.note = dictionary["description"] as? String ?? ""
        self.isAllDay = (dictionary["is_all_day"] as? Int ?? 0) != 0
    }
}

struct EventEditorView: View {
    let event: ScheduleEvent?
    let onSaved: (Date) -> Void
    @ObservedObject private var settings = AppSettings.shared
    @Environment(\.dismiss) private var dismiss
    @State private var title: String
    @State private var start: Date
    @State private var end: Date
    @State private var location: String
    @State private var note: String
    @State private var isAllDay: Bool
    @State private var isSaving = false
    @State private var errorMessage = ""
    @State private var confirmDelete = false
    @State private var requestId = UUID().uuidString
    @State private var lastCreatePayload: Data?

    init(event: ScheduleEvent? = nil, selectedDate: Date, initialTitle: String = "", onSaved: @escaping (Date) -> Void) {
        self.event = event
        self.onSaved = onSaved
        let proposedStart = ScheduleClock.calendar.date(bySettingHour: 10, minute: 0, second: 0, of: selectedDate) ?? selectedDate
        _title = State(initialValue: event?.title ?? initialTitle)
        _start = State(initialValue: event?.start ?? proposedStart)
        _end = State(initialValue: event?.end ?? proposedStart.addingTimeInterval(3600))
        _location = State(initialValue: event?.location ?? "")
        _note = State(initialValue: event?.note ?? "")
        _isAllDay = State(initialValue: event?.isAllDay ?? false)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("일정") {
                    TextField("일정 제목", text: $title)
                        .accessibilityIdentifier("event-title")
                    Toggle("종일", isOn: $isAllDay)
                    DatePicker("시작", selection: $start, displayedComponents: isAllDay ? [.date] : [.date, .hourAndMinute])
                    DatePicker("종료", selection: $end, displayedComponents: isAllDay ? [.date] : [.date, .hourAndMinute])
                }
                Section("장소와 메모") {
                    TextField("장소 (선택)", text: $location)
                    TextEditor(text: $note).frame(minHeight: 90)
                        .accessibilityIdentifier("event-note")
                }
                if !errorMessage.isEmpty {
                    Section { Text(errorMessage).foregroundStyle(AriaTheme.rose) }
                }
                Section {
                    Text("저장한 일정은 집의 ARIA와 함께 사용해요. 날짜와 시간은 한국 시간 기준이에요.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                if event != nil {
                    Section {
                        Button("일정 삭제", role: .destructive) { confirmDelete = true }
                            .disabled(isSaving)
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .disabled(isSaving)
            .background(AriaTheme.bg)
            .navigationTitle(event == nil ? "일정 추가" : "일정 수정")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("취소") { dismiss() }.disabled(isSaving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isSaving ? "저장 중…" : "저장", action: save)
                        .disabled(isSaving || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        .accessibilityIdentifier("event-save")
                }
            }
            .interactiveDismissDisabled(isSaving)
            .confirmationDialog("이 일정을 삭제할까요?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("삭제", role: .destructive, action: delete)
            }
        }
        .environment(\.timeZone, ScheduleClock.timeZone)
        .environment(\.locale, Locale(identifier: "ko_KR"))
        .tint(AriaTheme.mint)
        .preferredColorScheme(.dark)
    }

    private func save() {
        let first = isAllDay ? ScheduleClock.calendar.startOfDay(for: start) : start
        let last = isAllDay ? ScheduleClock.calendar.startOfDay(for: end).addingTimeInterval(24 * 3600 - 1) : end
        guard last > first else {
            errorMessage = "종료 시각은 시작 시각보다 늦어야 해요."
            return
        }
        isSaving = true
        errorMessage = ""
        var body: [String: Any] = [
            "title": title.trimmingCharacters(in: .whitespacesAndNewlines),
            "start_at": ScheduleClock.string(first), "end_at": ScheduleClock.string(last),
            "location": location.trimmingCharacters(in: .whitespacesAndNewlines),
            "description": note, "is_all_day": isAllDay ? 1 : 0
        ]
        if event == nil {
            let encoded = try? JSONSerialization.data(withJSONObject: body, options: .sortedKeys)
            if let previous = lastCreatePayload, previous != encoded { requestId = UUID().uuidString }
            lastCreatePayload = encoded
            body["request_id"] = requestId
        }
        Task {
            defer { isSaving = false }
            do {
                let api = AriaAPI(baseUrl: settings.serverUrl)
                if let event {
                    _ = try await api.updateEvent(event.id, body: body)
                } else {
                    _ = try await api.createEvent(body)
                }
                onSaved(first)
                dismiss()
            } catch {
                errorMessage = "저장 결과를 확인하지 못했어요. 입력 내용은 유지돼요. \(error.localizedDescription)"
            }
        }
    }

    private func delete() {
        guard let event else { return }
        isSaving = true
        errorMessage = ""
        Task {
            defer { isSaving = false }
            do {
                _ = try await AriaAPI(baseUrl: settings.serverUrl).deleteEvent(event.id)
                onSaved(start)
                dismiss()
            } catch {
                errorMessage = "삭제하지 못했어요. \(error.localizedDescription)"
            }
        }
    }
}
