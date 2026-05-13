import SwiftUI

struct InsightView: View {
    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    EditorialInsightHero()
                        .padding(.horizontal, 28)
                        .padding(.top, 28)
                    InsightDividerTitle(label: "수면", right: "평균 01:12")
                        .padding(.horizontal, 28)
                        .padding(.top, 28)
                    SleepStickChart()
                        .padding(.horizontal, 28)
                        .padding(.top, 12)
                    InsightDividerTitle(label: "수분", right: "목표의 62%")
                        .padding(.horizontal, 28)
                        .padding(.top, 28)
                    HydrationEditorialPanel()
                        .padding(.horizontal, 28)
                        .padding(.top, 12)
                    InsightDividerTitle(label: "할 일", right: "11 / 14")
                        .padding(.horizontal, 28)
                        .padding(.top, 28)
                    TasksSparkPanel()
                        .padding(.horizontal, 28)
                        .padding(.top, 14)
                    InsightPatternEssay()
                        .padding(.horizontal, 28)
                        .padding(.top, 30)
                        .padding(.bottom, 112)
                }
            }
        }
    }
}

private struct EditorialInsightHero: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("인사이트 · 7일")
                .font(AriaTheme.label())
                .tracking(1.6)
                .foregroundColor(AriaTheme.mint)
            VStack(alignment: .leading, spacing: 2) {
                Text("요즘").font(AriaTheme.editorial(38))
                Text("평소보다 늦게").font(AriaTheme.editorial(38)).foregroundColor(AriaTheme.textSecondary)
                Text("자고 있어.").font(AriaTheme.editorial(38)).foregroundColor(AriaTheme.mint)
            }
            .foregroundColor(AriaTheme.textPrimary)
            Text("한 주 동안 취침 시간이 23:40에서 01:12로 늦춰졌어요. 특히 화요일이 가장 늦어요 — 3주 연속.")
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.textDim)
                .lineSpacing(5)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 320, alignment: .leading)
        }
    }
}

private struct InsightDividerTitle: View {
    let label: String
    var right: String? = nil

    var body: some View {
        HStack(spacing: 12) {
            Text(label).font(AriaTheme.label()).tracking(1.5).foregroundColor(AriaTheme.textDim)
            Rectangle().fill(AriaTheme.hairline).frame(height: 1)
            if let right {
                Text(right).font(AriaTheme.mono(10)).tracking(0.8).foregroundColor(AriaTheme.textDim)
            }
        }
    }
}

private struct SleepStickChart: View {
    private let days = ["M", "T", "W", "T", "F", "S", "S"]
    private let sleep: [(Double, Double)] = [(23.6, 31.2), (24.5, 31.4), (25.2, 31.5), (23.8, 31.0), (24.2, 30.8), (25.5, 33.1), (25.1, 31.5)]

    var body: some View {
        Canvas { context, size in
            let start = 22.0
            let end = 33.0
            func y(_ hour: Double) -> CGFloat { 12 + CGFloat((hour - start) / (end - start)) * (size.height - 28) }
            let col = size.width / CGFloat(days.count)
            for hour in stride(from: 24.0, through: 32.0, by: 2.0) {
                var path = Path()
                path.move(to: CGPoint(x: 0, y: y(hour)))
                path.addLine(to: CGPoint(x: size.width, y: y(hour)))
                context.stroke(path, with: .color(AriaTheme.hairline), lineWidth: 1)
            }
            var avg = Path()
            avg.move(to: CGPoint(x: 0, y: y(24.7)))
            avg.addLine(to: CGPoint(x: size.width, y: y(24.7)))
            context.stroke(avg, with: .color(AriaTheme.mint.opacity(0.45)), style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            for (index, item) in sleep.enumerated() {
                let x = col * CGFloat(index) + col / 2
                var bar = Path()
                bar.move(to: CGPoint(x: x, y: y(item.0)))
                bar.addLine(to: CGPoint(x: x, y: y(item.1)))
                context.stroke(bar, with: .color(item.0 > 24.5 ? AriaTheme.mint.opacity(0.9) : AriaTheme.textSecondary.opacity(0.45)), style: StrokeStyle(lineWidth: 8, lineCap: .round))
            }
        }
        .frame(height: 132)
        .overlay(alignment: .bottom) {
            HStack {
                ForEach(Array(days.enumerated()), id: \.offset) { index, day in
                    Text(day).font(AriaTheme.mono(9)).foregroundColor(index == days.count - 1 ? AriaTheme.mint : AriaTheme.textDim).frame(maxWidth: .infinity)
                }
            }
        }
    }
}

private struct HydrationEditorialPanel: View {
    var body: some View {
        HStack(spacing: 28) {
            ZStack {
                Circle().stroke(AriaTheme.hairline, lineWidth: 2)
                Circle().trim(from: 0, to: 5 / 8).stroke(AriaTheme.mint, style: StrokeStyle(lineWidth: 3, lineCap: .round)).rotationEffect(.degrees(-90))
                VStack(spacing: 0) {
                    Text("5").font(AriaTheme.editorial(34)).foregroundColor(AriaTheme.textPrimary)
                    Text("/ 8").font(AriaTheme.mono(9)).tracking(1.5).foregroundColor(AriaTheme.textDim)
                }
            }
            .frame(width: 124, height: 124)
            VStack(alignment: .leading, spacing: 16) {
                Text("다섯 잔 마셨고,\n세 잔 남았어.")
                    .font(AriaTheme.editorial(22))
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineSpacing(5)
                HStack(spacing: 6) {
                    ForEach(Array([0.7, 1.0, 0.85, 0.6, 0.9, 0.5, 0.62].enumerated()), id: \.offset) { index, value in
                        Capsule().fill((index == 6 ? AriaTheme.mint : AriaTheme.textSecondary).opacity(index == 6 ? 1 : 0.35)).frame(width: 12, height: 24 * CGFloat(value)).frame(height: 24, alignment: .bottom)
                    }
                }
            }
        }
    }
}

private struct TasksSparkPanel: View {
    private let series: [CGFloat] = [8, 9, 11, 7, 10, 12, 11, 9, 13, 12, 11, 14, 10, 11]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Canvas { context, size in
                let maxValue = (series.max() ?? 14) * 1.2
                func point(_ value: CGFloat, _ index: Int) -> CGPoint {
                    CGPoint(x: CGFloat(index) / CGFloat(series.count - 1) * size.width, y: size.height - 4 - value / maxValue * (size.height - 18))
                }
                var line = Path()
                line.move(to: point(series[0], 0))
                for index in series.indices.dropFirst() { line.addLine(to: point(series[index], index)) }
                context.stroke(line, with: .color(AriaTheme.mint), style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round))
            }
            .frame(height: 76)
            HStack(alignment: .bottom) {
                Text("11").font(AriaTheme.editorial(24)).foregroundColor(AriaTheme.textPrimary)
                Text("/ 14").font(AriaTheme.editorial(22)).foregroundColor(AriaTheme.textDim)
                Spacer()
                Text("14 day rolling").font(AriaTheme.mono(10)).tracking(0.8).foregroundColor(AriaTheme.textDim)
            }
        }
    }
}

private struct InsightPatternEssay: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            InsightDividerTitle(label: "발견한 패턴")
            Text("아침 브리핑을 건너뛴 날엔 평균적으로 할 일을 두 개 덜 끝냈어. 연결고리는 작지만 꾸준해.")
                .font(AriaTheme.editorial(17))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(7)
                .fixedSize(horizontal: false, vertical: true)
            Text("신뢰도 · 중 · 6주 데이터")
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.textDim)
        }
    }
}
