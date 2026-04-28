package ai.aria.mobile.ui.theme

import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.ui.graphics.Color

/**
 * 목표 무드:
 * - 토스처럼 "깨끗한 여백 + 또렷한 텍스트 + 부드러운 카드"
 * - 동시에 ARIA/JARVIS 느낌의 "딥블루 기반 + 민트 포인트"
 */
internal object AriaPalette {
    // Jarvis-ish accent (민트 계열)
    val Mint = Color(0xFF35E0C5)
    val MintSoft = Color(0xFFB9FFF3)

    // Deep navy background
    val Navy0 = Color(0xFF060B14)
    val Navy1 = Color(0xFF0B1324)
    val Navy2 = Color(0xFF101B33)

    // Neutral surfaces / text
    val Ink = Color(0xFF0B1220)
    val InkSoft = Color(0xFF2A3448)
    val Sand = Color(0xFFF6F7FB)
    val Surface = Color(0xFFFFFFFF)

    // Status
    val Coral = Color(0xFFFF5C7A)
    val Amber = Color(0xFFFFB020)
}

internal val AriaDarkColorScheme = darkColorScheme(
    primary = AriaPalette.Mint,
    onPrimary = Color(0xFF00130F),
    secondary = Color(0xFF7AA2FF),
    onSecondary = Color(0xFF07101F),
    tertiary = AriaPalette.Coral,
    onTertiary = Color.White,
    surfaceTint = AriaPalette.Mint,

    background = AriaPalette.Navy0,
    onBackground = Color(0xFFEAF0FF),
    surface = AriaPalette.Navy1,
    onSurface = Color(0xFFEAF0FF),
    surfaceVariant = AriaPalette.Navy2,
    onSurfaceVariant = Color(0xFFC8D2EF),

    outline = Color(0xFF2A3B63),
)

internal val AriaLightColorScheme = lightColorScheme(
    primary = Color(0xFF0B5CFF), // 토스 느낌의 선명한 블루
    onPrimary = Color.White,
    secondary = Color(0xFF00B7A6), // 민트 포인트
    onSecondary = Color(0xFF00201C),
    tertiary = AriaPalette.Coral,
    onTertiary = Color.White,
    surfaceTint = Color(0xFF0B5CFF),

    background = AriaPalette.Sand,
    onBackground = AriaPalette.Ink,
    surface = AriaPalette.Surface,
    onSurface = AriaPalette.Ink,
    surfaceVariant = Color(0xFFF1F3F9),
    onSurfaceVariant = AriaPalette.InkSoft,

    outline = Color(0xFFD7DCEB),
)

