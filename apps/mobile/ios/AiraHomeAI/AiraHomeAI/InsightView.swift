import SwiftUI

struct InsightView: View {
    @StateObject private var vm = InsightViewModel()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("인사이트")
                    .font(.title2.bold())
                Text("숫자 나열보다 패턴과 해석이 먼저 보이도록 정리했어요.")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
                    .padding(.top, 6)

                switch vm.state {
                case .idle, .loading:
                    Text("불러오는 중이에요...")
                        .font(.subheadline)
                        .foregroundColor(.secondary)
                        .padding(.top, 12)

                case .error(let msg):
                    Text(msg)
                        .font(.subheadline)
                        .foregroundColor(.red)
                        .padding(.top, 12)

                case .success(let data):
                    InsightContent(data: data)
                }
            }
            .padding(16)
        }
        .onAppear {
            if case .idle = vm.state { vm.refresh() }
        }
    }
}

private struct InsightContent: View {
    let data: [String: Any]

    var conditionLabel: String { data["condition_label"] as? String ?? "" }
    var conditionTotal: Int?   { data["condition_total"] as? Int }
    var avgSleep: String       { data["avg_sleep"] as? String ?? "-" }
    var waterCups: Int         { data["water_cups"] as? Int ?? 0 }

    var headline: String {
        var parts: [String] = []
        if let total = conditionTotal { parts.append("오늘 컨디션 \(total)점") }
        if !conditionLabel.isEmpty { parts.append(conditionLabel) }
        return parts.isEmpty ? "이번 주 리듬을 확인해보세요." : parts.joined(separator: " · ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(headline)
                .font(.headline)
                .padding(.top, 14)

            RoundedRectangle(cornerRadius: 20)
                .fill(Color(.secondarySystemBackground))
                .overlay(
                    VStack(alignment: .leading, spacing: 16) {
                        HStack {
                            MiniMetric(label: "평균 수면", value: avgSleep)
                            Spacer()
                            MiniMetric(label: "오늘 물", value: "\(waterCups)컵")
                        }

                        SoftBars(values: [
                            min(1.0, Float(waterCups) / 10.0),
                            Float(conditionTotal ?? 0) / 100.0,
                        ])
                    }
                    .padding(20)
                )
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct MiniMetric: View {
    let label: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.caption)
                .foregroundColor(.secondary)
            Text(value)
                .font(.headline)
        }
    }
}

private struct SoftBars: View {
    let values: [Float]

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            let h: CGFloat = 10
            let gap: CGFloat = 10
            Canvas { ctx, _ in
                for (i, val) in values.enumerated() {
                    let y = CGFloat(i) * (h + gap) + h / 2
                    let v = CGFloat(min(max(val, 0), 1))
                    ctx.stroke(
                        Path { p in p.move(to: .init(x: 0, y: y)); p.addLine(to: .init(x: w, y: y)) },
                        with: .color(.secondary.opacity(0.28)),
                        style: StrokeStyle(lineWidth: h, lineCap: .round)
                    )
                    if v > 0 {
                        ctx.stroke(
                            Path { p in p.move(to: .init(x: 0, y: y)); p.addLine(to: .init(x: w * v, y: y)) },
                            with: .color(.accentColor.opacity(i == 0 ? 0.9 : 0.55)),
                            style: StrokeStyle(lineWidth: h, lineCap: .round)
                        )
                    }
                }
            }
        }
        .frame(height: CGFloat(values.count) * 20)
        .padding(.top, 6)
    }
}
