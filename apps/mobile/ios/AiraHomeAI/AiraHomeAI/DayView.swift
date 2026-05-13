import SwiftUI

struct DayView: View {
    private let bodyStops: [LineStop] = [
        .init(time: "07:12", title: "기상 확인", meta: "카메라로 확인", y: 112, side: .left, color: AriaTheme.mint, highlight: true),
        .init(time: "07:40", title: "물 250ml", meta: "자동", y: 144, side: .left, color: AriaTheme.mint),
        .init(time: "09:05", title: "자세 흐트러짐", meta: "8분 후 교정됨", y: 235, side: .left, color: AriaTheme.rose),
        .init(time: "12:30", title: "점심", meta: "국수 · 대화에서", y: 470, side: .left, color: AriaTheme.mint),
        .init(time: "16:20", title: "산책", meta: "22분 · 1.4km", y: 720, side: .left, color: AriaTheme.mint),
        .init(time: "19:15", title: "귀가", meta: "자동 체크인", y: 918, side: .left, color: AriaTheme.mint),
        .init(time: "22:05", title: "취침 권장", meta: "ARIA 제안", y: 1100, side: .left, color: AriaTheme.mint, soft: true)
    ]

    private let mindStops: [LineStop] = [
        .init(time: "08:30", title: "아침 브리핑", meta: "52초", y: 198, side: .right, color: AriaTheme.gold),
        .init(time: "10:30", title: "엄마와 통화", meta: "14분 · 기록됨", y: 334, side: .right, color: AriaTheme.gold),
        .init(time: "11:40", title: "습관 유지", meta: "화요일 콜드브루", y: 412, side: .right, color: AriaTheme.gold, highlight: true),
        .init(time: "14:00", title: "집중 시간", meta: "디자인 · 90분", y: 570, side: .right, color: AriaTheme.gold),
        .init(time: "15:02", title: "일정 이동", meta: "치과 → 금 10:30", y: 640, side: .right, color: AriaTheme.rose),
        .init(time: "19:46", title: "저녁 브리핑", meta: "내일 미팅 하나", y: 955, side: .right, color: AriaTheme.gold)
    ]

    var body: some View {
        ZStack(alignment: .top) {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                ZStack(alignment: .topLeading) {
                    DayCanvas()
                    ForEach(bodyStops + mindStops) { stop in
                        LineStopView(stop: stop)
                    }
                }
                .frame(height: 1280)
                .padding(.top, 112)
                .padding(.bottom, 90)
            }
            DayHeader()
        }
    }
}

private struct DayHeader: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("오늘의 라인")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.mint)
                Spacer()
                Text("06:00 → 지금")
                    .font(AriaTheme.mono(10))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.textDim)
            }
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text("5월 12일")
                    .font(AriaTheme.editorial(32))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("· 화")
                    .font(AriaTheme.editorial(30))
                    .foregroundColor(AriaTheme.textDim)
            }
            .padding(.top, 6)
            HStack(spacing: 18) {
                Legend(label: "Body", color: AriaTheme.mint)
                Legend(label: "Mind", color: AriaTheme.gold)
                Spacer()
                Text("13개 기억됨")
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.textDim)
            }
            .padding(.top, 14)
        }
        .padding(.horizontal, 28)
        .padding(.top, 12)
        .padding(.bottom, 18)
        .background(LinearGradient(colors: [AriaTheme.bg, AriaTheme.bg.opacity(0.88), .clear], startPoint: .top, endPoint: .bottom))
    }
}

private struct Legend: View {
    let label: String
    let color: Color

    var body: some View {
        HStack(spacing: 8) {
            Capsule().fill(color).frame(width: 18, height: 3)
            Text(label).font(AriaTheme.label()).foregroundColor(AriaTheme.textDim)
        }
    }
}

private struct DayCanvas: View {
    var body: some View {
        Canvas { context, size in
            let xBody = size.width * 0.28
            let xMind = size.width * 0.68
            for (label, y) in [("06:00", 70), ("09:00", 230), ("12:00", 430), ("15:00", 630), ("18:00", 840), ("21:00", 1040)] {
                var rule = Path()
                rule.move(to: CGPoint(x: 0, y: CGFloat(y)))
                rule.addLine(to: CGPoint(x: size.width, y: CGFloat(y)))
                context.stroke(rule, with: .color(AriaTheme.hairline), lineWidth: 1)
                context.draw(Text(label).font(AriaTheme.mono(9)).foregroundColor(AriaTheme.textDim), at: CGPoint(x: 38, y: CGFloat(y) - 9))
            }
            var bodyLine = Path()
            bodyLine.move(to: CGPoint(x: xBody, y: 112))
            bodyLine.addLine(to: CGPoint(x: xBody, y: 1100))
            context.stroke(bodyLine, with: .color(AriaTheme.mint), style: StrokeStyle(lineWidth: 3, lineCap: .round))

            var mindLine = Path()
            mindLine.move(to: CGPoint(x: xMind, y: 198))
            mindLine.addLine(to: CGPoint(x: xMind, y: 955))
            context.stroke(mindLine, with: .color(AriaTheme.gold.opacity(0.9)), style: StrokeStyle(lineWidth: 2.5, lineCap: .round))

            var now = Path()
            now.move(to: CGPoint(x: 0, y: 990))
            now.addLine(to: CGPoint(x: size.width, y: 990))
            context.stroke(now, with: .color(AriaTheme.mint.opacity(0.35)), style: StrokeStyle(lineWidth: 1, dash: [2, 3]))
            context.draw(Text("NOW").font(AriaTheme.mono(10)).foregroundColor(AriaTheme.mint), at: CGPoint(x: size.width - 38, y: 980))
        }
    }
}

private struct LineStopView: View {
    let stop: LineStop

    private var x: CGFloat { stop.side == .left ? 0.28 : 0.68 }
    private var labelX: CGFloat { stop.side == .left ? 0.15 : 0.82 }

    var body: some View {
        GeometryReader { proxy in
            let lineX = proxy.size.width * x
            let textX = proxy.size.width * labelX
            ZStack {
                Circle()
                    .fill(stop.highlight ? stop.color : AriaTheme.bg)
                    .overlay(Circle().strokeBorder(stop.color, lineWidth: 2))
                    .shadow(color: stop.color.opacity(stop.highlight ? 0.8 : 0.25), radius: stop.highlight ? 18 : 8)
                    .frame(width: stop.highlight ? 14 : 8, height: stop.highlight ? 14 : 8)
                    .position(x: lineX, y: stop.y)
                VStack(alignment: stop.side == .left ? .trailing : .leading, spacing: 2) {
                    Text(stop.time)
                        .font(AriaTheme.mono(10))
                        .tracking(0.8)
                        .foregroundColor(stop.color)
                    Text(stop.title)
                        .font(stop.soft ? AriaTheme.editorial(13) : .system(size: 13, weight: stop.highlight ? .medium : .regular))
                        .foregroundColor(stop.soft ? AriaTheme.textDim : AriaTheme.textPrimary)
                    Text(stop.meta)
                        .font(.system(size: 10))
                        .foregroundColor(AriaTheme.textDim)
                }
                .frame(width: 118, alignment: stop.side == .left ? .trailing : .leading)
                .position(x: textX, y: stop.y + 4)
            }
        }
    }
}

private struct LineStop: Identifiable {
    enum Side { case left, right }
    let id = UUID()
    let time: String
    let title: String
    let meta: String
    let y: CGFloat
    let side: Side
    let color: Color
    var highlight = false
    var soft = false
}
