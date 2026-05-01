import SwiftUI

struct AriaPresenceOrb: View {
    var diameter: CGFloat = 220
    var calm: Bool = true

    @State private var breath: CGFloat = 0.92
    @State private var halo: CGFloat = 0.22

    private let teal = Color(red: 0.0, green: 0.824, blue: 0.725)

    var body: some View {
        ZStack {
            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            teal.opacity(halo * 0.50),
                            teal.opacity(halo * 0.20),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 1.55 * breath
                    )
                )
                .frame(width: diameter * 1.55 * breath, height: diameter * 1.55 * breath)

            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            teal.opacity(halo * 0.55),
                            teal.opacity(0.10),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 1.15 * breath
                    )
                )
                .frame(width: diameter * 1.15 * breath, height: diameter * 1.15 * breath)

            Circle()
                .fill(
                    RadialGradient(
                        colors: [
                            teal.opacity(0.55),
                            teal.opacity(0.25),
                            .clear,
                        ],
                        center: .center,
                        startRadius: 0,
                        endRadius: diameter * 0.5 * 0.72 * breath
                    )
                )
                .frame(width: diameter * 0.72 * breath, height: diameter * 0.72 * breath)

            Circle()
                .fill(teal.opacity(0.90))
                .shadow(color: teal.opacity(0.80), radius: 8)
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

struct AriaPresenceOrb_Previews: PreviewProvider {
    static var previews: some View {
        ZStack {
            Color(red: 0.024, green: 0.035, blue: 0.078).ignoresSafeArea()
            AriaPresenceOrb()
        }
    }
}
