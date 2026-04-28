import SwiftUI

struct AriaPresenceOrb: View {
    var diameter: CGFloat = 220
    var calm: Bool = true

    @State private var breath: CGFloat = 0.92
    @State private var halo: CGFloat = 0.22

    private let teal   = Color(red: 0.243, green: 0.906, blue: 0.839)
    private let blue   = Color(red: 0.357, green: 0.549, blue: 1.0)
    private let violet = Color(red: 0.608, green: 0.486, blue: 1.0)

    var body: some View {
        ZStack {
            // Outer halo (blue → violet)
            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            blue.opacity(halo * 0.45),
                            violet.opacity(halo * 0.20),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 1.55 * breath
                    )
                )
                .frame(width: diameter * 1.55 * breath, height: diameter * 1.55 * breath)

            // Teal mid ring
            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            teal.opacity(halo * 0.55),
                            blue.opacity(0.12),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 1.15 * breath
                    )
                )
                .frame(width: diameter * 1.15 * breath, height: diameter * 1.15 * breath)

            // Soft core
            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            Color.white.opacity(0.18),
                            teal.opacity(0.35),
                            blue.opacity(0.12),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 0.72 * breath
                    )
                )
                .frame(width: diameter * 0.72 * breath, height: diameter * 0.72 * breath)

            // Bright nucleus
            Circle()
                .fill(Color.white.opacity(0.35))
                .frame(
                    width: diameter * 0.08 * breath,
                    height: diameter * 0.08 * breath
                )
        }
        .frame(width: diameter, height: diameter)
        .onAppear {
            withAnimation(
                .easeInOut(duration: calm ? 3.2 : 1.8)
                .repeatForever(autoreverses: true)
            ) { breath = 1.04 }

            withAnimation(
                .easeInOut(duration: calm ? 4.0 : 2.0)
                .repeatForever(autoreverses: true)
            ) { halo = 0.38 }
        }
    }
}

#Preview {
    ZStack {
        Color(red: 0.024, green: 0.035, blue: 0.078).ignoresSafeArea()
        AriaPresenceOrb()
    }
}
