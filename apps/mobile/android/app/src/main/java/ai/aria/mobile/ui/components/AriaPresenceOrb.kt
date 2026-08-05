package ai.aria.mobile.ui.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.min

private val AuroraTeal = Color(0xFF3EE8D6)
private val AuroraBlue = Color(0xFF5B8CFF)
private val AuroraViolet = Color(0xFF9B7CFF)

/**
 * Emotional center of the home screen — soft multi-hue glow with slow “breathing”.
 */
@Composable
fun AriaPresenceOrb(
    modifier: Modifier = Modifier,
    diameter: Dp = 208.dp,
    calm: Boolean = true,
) {
    val transition = rememberInfiniteTransition(label = "presence")
    val breath by transition.animateFloat(
        initialValue = 0.92f,
        targetValue = 1.04f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (calm) 3200 else 1800),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "breath",
    )
    val halo by transition.animateFloat(
        initialValue = 0.22f,
        targetValue = 0.38f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (calm) 4000 else 2000),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "halo",
    )
    val drift by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 11000),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "drift",
    )

    Box(modifier = modifier.size(diameter), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.size(diameter)) {
            val r = min(size.width, size.height) / 2f
            val cx = size.width / 2f
            val cy = size.height / 2f
            val shift = (drift - 0.5f) * r * 0.08f

            // Wide outer halo (blue → violet)
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        AuroraBlue.copy(alpha = halo * 0.45f),
                        AuroraViolet.copy(alpha = halo * 0.2f),
                        Color.Transparent,
                    ),
                    center = Offset(cx + shift, cy - shift),
                    radius = r * 1.55f * breath,
                ),
                radius = r * 1.55f * breath,
            )

            // Teal mid ring
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        AuroraTeal.copy(alpha = halo * 0.55f),
                        AuroraBlue.copy(alpha = 0.12f),
                        Color.Transparent,
                    ),
                    center = Offset(cx - shift * 0.6f, cy + shift * 0.4f),
                    radius = r * 1.15f * breath,
                ),
                radius = r * 1.15f * breath,
            )

            // Soft core
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        Color.White.copy(alpha = 0.18f),
                        AuroraTeal.copy(alpha = 0.35f),
                        AuroraBlue.copy(alpha = 0.12f),
                        Color.Transparent,
                    ),
                    center = Offset(cx * 0.94f, cy * 0.88f),
                    radius = r * 0.72f * breath,
                ),
                radius = r * 0.72f * breath,
            )

            // Bright nucleus
            drawCircle(
                color = Color.White.copy(alpha = 0.35f),
                radius = r * 0.08f * breath,
            )
        }
    }
}
