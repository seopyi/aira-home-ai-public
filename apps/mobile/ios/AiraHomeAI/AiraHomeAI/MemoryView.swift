import SwiftUI
import Combine

struct MemoryView: View {
    @StateObject private var vm = MemoryViewModel()
    @State private var showDeleteAll = false

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 0) {
                // 헤더
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("장기 기억")
                            .font(AriaTheme.title())
                            .foregroundColor(AriaTheme.textPrimary)
                        Text("ARIA가 나에 대해 기억하는 것들이에요.")
                            .font(AriaTheme.caption())
                            .foregroundColor(AriaTheme.textSecondary)
                    }
                    Spacer()
                    if !vm.memories.isEmpty {
                        Button(action: { showDeleteAll = true }) {
                            Text("전체 삭제")
                                .font(.system(size: 12, weight: .medium))
                                .foregroundColor(AriaTheme.urgent.opacity(0.8))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .background(
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .fill(AriaTheme.urgent.opacity(0.08))
                                )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 22)
                .padding(.top, 20)
                .padding(.bottom, 20)

                // 카테고리 필터
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        CategoryChip(label: "전체", selected: vm.filter == nil) {
                            vm.setFilter(nil)
                        }
                        ForEach(MemoryCategory.allCases) { cat in
                            CategoryChip(label: cat.label, selected: vm.filter == cat.rawValue) {
                                vm.setFilter(cat.rawValue)
                            }
                        }
                    }
                    .padding(.horizontal, 22)
                }
                .padding(.bottom, 16)

                // 목록
                ScrollView(showsIndicators: false) {
                    VStack(spacing: 10) {
                        if let mutationError = vm.mutationError {
                            Text(mutationError)
                                .font(AriaTheme.caption())
                                .foregroundColor(AriaTheme.urgent)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(12)
                                .background(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .fill(AriaTheme.urgent.opacity(0.08))
                                )
                        }
                        switch vm.loadState {
                        case .loading:
                            LoadingRow().padding(.top, 40)

                        case .error(let msg):
                            ErrorRow(message: msg).padding(.top, 24)

                        case .ready:
                            if vm.filtered.isEmpty {
                                EmptyState(
                                    icon: "brain",
                                    title: "기억이 없어요",
                                    subtitle: "ARIA와 대화하면 자동으로 쌓여요."
                                )
                                .padding(.top, 60)
                            } else {
                                ForEach(vm.filtered) { item in
                                    MemoryRow(item: item) {
                                        vm.forget(item)
                                    }
                                }
                            }
                        }
                        Spacer().frame(height: 100)
                    }
                    .padding(.horizontal, 22)
                }
                .refreshable { vm.load() }
            }
        }
        .onAppear { vm.load() }
        .confirmationDialog("모든 기억을 삭제할까요?", isPresented: $showDeleteAll, titleVisibility: .visible) {
            Button("전체 삭제", role: .destructive) { vm.forgetAll() }
            Button("취소", role: .cancel) {}
        } message: {
            Text("삭제된 기억은 복구할 수 없어요.")
        }
    }
}

// MARK: - Row

private struct MemoryRow: View {
    let item: MemoryItem
    let onDelete: () -> Void
    @State private var showConfirm = false

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            // 카테고리 뱃지
            Text(item.categoryLabel)
                .font(.system(size: 10, weight: .semibold))
                .foregroundColor(AriaTheme.mint)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(AriaTheme.mint.opacity(0.12))
                )
                .frame(minWidth: 44, alignment: .center)
                .padding(.top, 2)

            VStack(alignment: .leading, spacing: 4) {
                Text(item.key)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundColor(AriaTheme.textSecondary)
                Text(item.value)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                Text(item.updatedAt)
                    .font(.system(size: 11))
                    .foregroundColor(AriaTheme.textDim)
                    .padding(.top, 2)
            }

            Spacer()

            Button(action: { showConfirm = true }) {
                Image(systemName: "trash")
                    .font(.system(size: 14))
                    .foregroundColor(AriaTheme.urgent.opacity(0.5))
            }
            .buttonStyle(.plain)
            .confirmationDialog("이 기억을 삭제할까요?", isPresented: $showConfirm) {
                Button("삭제", role: .destructive) { onDelete() }
                Button("취소", role: .cancel) {}
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.surface)
        )
    }
}

// MARK: - Category chip

private struct CategoryChip: View {
    let label: String
    let selected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(label)
                .font(.system(size: 12, weight: selected ? .semibold : .regular))
                .foregroundColor(selected ? .black : AriaTheme.textSecondary)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(Capsule().fill(selected ? AriaTheme.mint : AriaTheme.surface))
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Model

struct MemoryItem: Identifiable {
    let id: String
    let category: String
    let key: String
    let value: String
    let updatedAt: String

    var categoryLabel: String { MemoryCategory(rawValue: category)?.label ?? category }
}

enum MemoryCategory: String, CaseIterable, Identifiable {
    case preference, fact, habit, health, goal, relationship
    var id: String { rawValue }
    var label: String {
        switch self {
        case .preference:   return "취향"
        case .fact:         return "사실"
        case .habit:        return "습관"
        case .health:       return "건강"
        case .goal:         return "목표"
        case .relationship: return "관계"
        }
    }
}

// MARK: - ViewModel

@MainActor
class MemoryViewModel: ObservableObject {
    enum LoadState { case loading, ready, error(String) }

    @Published var memories: [MemoryItem] = []
    @Published var loadState: LoadState = .loading
    @Published var filter: String? = nil
    @Published var mutationError: String?

    var filtered: [MemoryItem] {
        guard let f = filter else { return memories }
        return memories.filter { $0.category == f }
    }

    private var api: AriaAPI { AriaAPI(baseUrl: AppSettings.shared.serverUrl) }

    func setFilter(_ category: String?) {
        filter = category
    }

    func load() {
        loadState = .loading
        mutationError = nil
        Task {
            do {
                let rows = try await api.listMemory()
                memories = rows.compactMap { row -> MemoryItem? in
                    guard let key = row["key"] as? String,
                          let value = row["value"] as? String else { return nil }
                    let id = (row["id"] as? String) ?? key
                    let category = row["category"] as? String ?? "fact"
                    let updatedAt = (row["updated_at"] as? String).map { String($0.prefix(10)) } ?? ""
                    return MemoryItem(id: id, category: category, key: key, value: value, updatedAt: updatedAt)
                }
                loadState = .ready
            } catch {
                loadState = .error(error.localizedDescription)
            }
        }
    }

    func forget(_ item: MemoryItem) {
        Task {
            do {
                _ = try await api.forgetMemory(key: item.key)
                memories.removeAll { $0.id == item.id }
                mutationError = nil
            } catch {
                mutationError = "기억을 삭제하지 못했어요: \(error.localizedDescription)"
            }
        }
    }

    func forgetAll() {
        Task {
            do {
                _ = try await api.forgetAllMemory()
                memories = []
                mutationError = nil
            } catch {
                mutationError = "기억을 초기화하지 못했어요: \(error.localizedDescription)"
            }
        }
    }
}
