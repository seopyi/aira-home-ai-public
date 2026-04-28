package ai.aria.mobile.ui.screens

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.components.AriaCard
import ai.aria.mobile.ui.components.AriaScreenHeader
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.InsightViewModel

@Composable
fun InsightScreen(
    contentPadding: PaddingValues,
    vm: InsightViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.refresh()
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        AriaScreenHeader(
            title = "인사이트",
            subtitle = "숫자 나열보다 패턴과 해석이 먼저 보이도록 정리했어요.",
        )

        when (val s = state) {
            UiState.Idle, UiState.Loading -> Text("불러오는 중이에요...", modifier = Modifier.padding(top = 12.dp))
            is UiState.Error -> Text(s.message, modifier = Modifier.padding(top = 12.dp))
            is UiState.Success -> {
                val conditionLabel = (s.data["condition_label"] as? String).orEmpty()
                val conditionTotal = (s.data["condition_total"] as? Int)
                val avgSleep = (s.data["avg_sleep"] as? String).orEmpty()
                val water = (s.data["water_cups"] as? Int) ?: 0

                val headline = buildString {
                    if (conditionTotal != null) append("오늘 컨디션 ${conditionTotal}점")
                    if (conditionLabel.isNotBlank()) append(" · $conditionLabel")
                }.ifBlank { "이번 주 리듬을 확인해보세요." }

                Text(
                    text = headline,
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(top = 14.dp),
                )

                AriaCard(modifier = Modifier.padding(top = 12.dp)) {
                    Row(modifier = Modifier.fillMaxWidth()) {
                        MiniMetric(label = "평균 수면", value = if (avgSleep.isBlank()) "-" else avgSleep)
                        Spacer(Modifier.weight(1f))
                        MiniMetric(label = "오늘 물", value = "${water}컵")
                    }
                    Spacer(Modifier.padding(6.dp))
                    SoftBars(
                        values = listOf(
                            water.coerceIn(0, 10).toFloat() / 10f,
                            (conditionTotal ?: 0).coerceIn(0, 100).toFloat() / 100f,
                        ),
                    )
                }
            }
        }
    }
}

@Composable
private fun MiniMetric(label: String, value: String) {
    Column {
        Text(
            text = label,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.65f),
        )
        Text(
            text = value,
            style = MaterialTheme.typography.titleMedium,
            modifier = Modifier.padding(top = 4.dp),
        )
    }
}

@Composable
private fun SoftBars(values: List<Float>, modifier: Modifier = Modifier) {
    val safe = values.map { it.coerceIn(0f, 1f) }
    val outline = MaterialTheme.colorScheme.outline.copy(alpha = 0.28f)
    val primaryStrong = MaterialTheme.colorScheme.primary.copy(alpha = 0.9f)
    val primarySoft = MaterialTheme.colorScheme.primary.copy(alpha = 0.55f)
    Canvas(modifier = modifier.fillMaxWidth().padding(top = 6.dp)) {
        val h = 10.dp.toPx()
        val gap = 10.dp.toPx()
        val startX = 0f
        val y1 = 0f
        val y2 = h + gap
        val maxW = size.width

        fun bar(y: Float, v: Float, colorAlpha: Float) {
            drawLine(
                color = outline,
                start = Offset(startX, y),
                end = Offset(maxW, y),
                strokeWidth = h,
                cap = androidx.compose.ui.graphics.StrokeCap.Round,
            )
            drawLine(
                color = if (colorAlpha > 0.7f) primaryStrong else primarySoft,
                start = Offset(startX, y),
                end = Offset(maxW * v, y),
                strokeWidth = h,
                cap = androidx.compose.ui.graphics.StrokeCap.Round,
            )
        }

        bar(y1, safe.getOrElse(0) { 0f }, 0.9f)
        bar(y2, safe.getOrElse(1) { 0f }, 0.55f)
    }
}
