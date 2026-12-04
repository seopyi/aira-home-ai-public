import SwiftUI

struct DeskNote: Decodable, Equatable {
    let key: String
    let body: String
    let version: Int
}

struct DeskNotesResponse: Decodable {
    let notes: [DeskNote]
}

struct DeskNoteConflict: Decodable {
    let current: DeskNote
}

/// 바탕화면의 '메모' 패널과 같은 글을 읽고 고친다. 캘린더 날짜에 적은 메모는 읽기만 한다.
/// 이 iPhone에 따로 저장하지 않으므로 서버에 연결돼 있을 때만 쓸 수 있다.
struct DeskNotesView: View {
    private static let limit = 10_000

    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var saved = ""     // 서버와 마지막으로 맞춘 글
    @State private var version = 0    // 그때의 버전 번호. 다른 기기가 먼저 고쳤는지 서버가 이 값으로 안다.
    @State private var dated: [DeskNote] = []
    @State private var loaded = false
    @State private var busy = false
    @State private var status = "불러오는 중이에요."
    @State private var confirmingClose = false
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)

    private var dirty: Bool { loaded && text != saved }
    // 서버는 글자 수를 유니코드 문자 단위로 센다.
    private var tooLong: Bool { text.unicodeScalars.count > Self.limit }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    AriaCard {
                        TextEditor(text: $text)
                            .frame(minHeight: 260)
                            .scrollContentBackground(.hidden)
                            .foregroundStyle(AriaTheme.textPrimary)
                            .disabled(!loaded)
                            .accessibilityLabel("바탕화면 메모")
                            .accessibilityIdentifier("desk-note-memo")
                    }
                    Text(tooLong ? "메모는 10,000자까지 적을 수 있어요." : status)
                        .font(.footnote)
                        .foregroundStyle(tooLong ? AriaTheme.rose : AriaTheme.textSecondary)
                        .accessibilityIdentifier("desk-note-status")
                    if !loaded && !busy {
                        Button("다시 불러오기") { Task { await load() } }
                    }
                    if !dated.isEmpty {
                        Text("날짜에 적은 메모")
                            .font(.headline)
                            .foregroundStyle(AriaTheme.textPrimary)
                            .padding(.top, 8)
                        ForEach(dated, id: \.key) { note in
                            AriaCard {
                                VStack(alignment: .leading, spacing: 6) {
                                    Text(String(note.key.dropFirst(5)))
                                        .font(.subheadline.monospacedDigit())
                                        .foregroundStyle(AriaTheme.textSecondary)
                                    Text(note.body)
                                        .font(.body)
                                        .foregroundStyle(AriaTheme.textPrimary)
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                        }
                        Text("날짜 메모는 바탕화면 캘린더에서 고쳐요.")
                            .font(.footnote)
                            .foregroundStyle(AriaTheme.textSecondary)
                    }
                }
                .padding(AriaTheme.pageInset)
                .frame(maxWidth: 620)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(AriaTheme.bg)
            .navigationTitle("바탕화면 메모")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("닫기") { if dirty { confirmingClose = true } else { dismiss() } }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("저장") { Task { await save() } }
                        .disabled(!dirty || busy || tooLong)
                        .accessibilityIdentifier("desk-note-save")
                }
            }
            .alert("저장하지 않고 닫을까요?", isPresented: $confirmingClose) {
                Button("계속 쓰기", role: .cancel) {}
                Button("닫기", role: .destructive) { dismiss() }
            }
        }
        .tint(AriaTheme.mint)
        .interactiveDismissDisabled(dirty)
        .task { await load() }
    }

    private func load() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            let notes = try await api.deskNotes()
            let memo = notes.first { $0.key == "memo" }
            text = memo?.body ?? ""
            saved = text
            version = memo?.version ?? 0
            dated = notes.filter { $0.key.hasPrefix("date:") && !$0.body.isEmpty }.sorted { $0.key > $1.key }
            loaded = true
            status = "바탕화면의 메모와 같은 글이에요."
        } catch {
            status = "메모를 불러오지 못했어요. 서버 연결을 확인해 주세요."
        }
    }

    private func save() async {
        guard dirty, !busy else { return }
        busy = true
        defer { busy = false }
        let body = text
        do {
            let result = try await api.saveDeskNote(key: "memo", body: body, baseVersion: version)
            if let note = result.saved {
                saved = body
                version = note.version
                status = "저장했어요. 바탕화면에는 1분 안에 보여요."
            } else if let theirs = result.conflict {
                // 다른 기기가 먼저 고쳤다. 어느 쪽 글도 버리지 않고 합쳐서 보여 주고, 확인한 뒤 다시 저장하게 한다.
                text = Self.merge(base: saved, mine: text, theirs: theirs.body)
                saved = theirs.body
                version = theirs.version
                status = "바탕화면에서 먼저 고친 내용이 있어 합쳤어요. 확인하고 다시 저장해 주세요."
            }
        } catch {
            status = "저장하지 못했어요. 연결을 확인하고 다시 눌러 주세요."
        }
    }

    /// 한쪽이 뒤에 덧붙이기만 했으면 덧붙인 부분만 옮기고, 아니면 둘 다 남긴다 (바탕화면과 같은 규칙).
    static func merge(base: String, mine: String, theirs: String) -> String {
        if mine == theirs || mine.isEmpty { return theirs }
        if theirs.isEmpty { return mine }
        if !base.isEmpty, mine.hasPrefix(base) { return theirs + String(mine.dropFirst(base.count)) }
        if !base.isEmpty, theirs.hasPrefix(base) { return mine + String(theirs.dropFirst(base.count)) }
        return theirs + "\n\n— iPhone에서 적은 내용 —\n" + mine
    }
}
