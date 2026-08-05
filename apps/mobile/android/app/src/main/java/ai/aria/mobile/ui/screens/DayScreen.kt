package ai.aria.mobile.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.EventAvailable
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.components.AriaCard
import ai.aria.mobile.ui.components.AriaScreenHeader
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.DayViewModel
import java.time.LocalDate
import java.time.YearMonth
import java.time.format.DateTimeFormatter
import java.util.Locale

private enum class DayMode { Timeline, Calendar }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DayScreen(
    contentPadding: PaddingValues,
    vm: DayViewModel = viewModel(),
) {
    val selected by vm.selectedDate.collectAsState()
    val dayState by vm.dayState.collectAsState()
    val monthState by vm.monthState.collectAsState()
    var mode by remember { mutableStateOf(DayMode.Timeline) }
    var month by remember { mutableStateOf(YearMonth.from(LocalDate.now())) }

    LaunchedEffect(Unit) {
        vm.loadDay(selected)
        vm.loadMonth(month)
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        AriaScreenHeader(
            title = "오늘",
            subtitle = "지금 ARIA가 모아 둔 하루를 타임라인과 달력으로 조용히 보여드릴게요.",
        )

        SingleChoiceSegmentedButtonRow(
            modifier = Modifier
                .padding(top = 18.dp)
                .fillMaxWidth(),
        ) {
            SegmentedButton(
                shape = SegmentedButtonDefaults.itemShape(index = 0, count = 2),
                onClick = { mode = DayMode.Timeline },
                selected = mode == DayMode.Timeline,
            ) {
                Text("타임라인")
            }
            SegmentedButton(
                shape = SegmentedButtonDefaults.itemShape(index = 1, count = 2),
                onClick = { mode = DayMode.Calendar },
                selected = mode == DayMode.Calendar,
            ) {
                Text("달력")
            }
        }

        if (mode == DayMode.Calendar) {
            MonthHeader(
                month = month,
                onPrev = {
                    month = month.minusMonths(1)
                    vm.loadMonth(month)
                },
                onNext = {
                    month = month.plusMonths(1)
                    vm.loadMonth(month)
                },
            )

            when (val ms = monthState) {
                UiState.Idle, UiState.Loading -> DayInlineLoading(
                    message = "달력을 불러오는 중이에요...",
                    modifier = Modifier.padding(top = 16.dp),
                )
                is UiState.Error -> DayErrorBanner(
                    message = ms.message,
                    modifier = Modifier.padding(top = 12.dp),
                )
                is UiState.Success -> {
                    Card(
                        modifier = Modifier
                            .padding(top = 12.dp)
                            .fillMaxWidth(),
                        shape = RoundedCornerShape(20.dp),
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
                        border = BorderStroke(
                            1.dp,
                            MaterialTheme.colorScheme.outline.copy(alpha = 0.12f),
                        ),
                    ) {
                        CalendarGrid(
                            month = ms.data.month,
                            countsByDay = ms.data.countsByDay,
                            selectedDate = selected,
                            onSelect = {
                                vm.selectDate(it)
                                mode = DayMode.Timeline
                            },
                            contentPadding = PaddingValues(12.dp),
                        )
                    }
                }
            }
        }

        Text(
            text = selected.format(
                DateTimeFormatter.ofPattern("yyyy년 M월 d일 (E)", Locale.KOREAN),
            ),
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.88f),
            modifier = Modifier.padding(top = 20.dp),
        )

        when (val ds = dayState) {
            UiState.Idle, UiState.Loading -> DayInlineLoading(
                message = "일정을 불러오는 중이에요...",
                modifier = Modifier.padding(top = 14.dp),
            )
            is UiState.Error -> DayErrorBanner(
                message = ds.message,
                modifier = Modifier.padding(top = 12.dp),
            )
            is UiState.Success -> {
                val primaryColor = MaterialTheme.colorScheme.primary
                val lineColor = MaterialTheme.colorScheme.outline.copy(alpha = 0.35f)
                val summary = ds.data.todaySummary
                if (summary != null) {
                    val water = (summary["water_cups"] as? Number)?.toInt() ?: 0
                    val tasks = (summary["tasks"] as? List<*>)?.size ?: 0
                    val alarms = (summary["alarms"] as? List<*>)?.size ?: 0
                    val lastSleep = (summary["last_sleep"] as? Map<*, *>) ?: emptyMap<Any, Any>()
                    val sleepLabel = (lastSleep["sleep_hours"] ?: lastSleep["duration_hours"] ?: "").toString()

                    AriaCard(modifier = Modifier.padding(top = 12.dp), title = "오늘 요약") {
                        Text(
                            text = "할 일 ${tasks}개 · 대기 알림 ${alarms}개 · 물 ${water}컵",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        if (sleepLabel.isNotBlank() && sleepLabel != "null") {
                            Text(
                                text = "최근 수면: $sleepLabel",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.75f),
                            )
                        }
                    }
                }

                if (ds.data.events.isEmpty()) {
                    DayEmptyTimelineCard()
                } else {
                    ds.data.events.forEachIndexed { idx, ev ->
                        val title = (ev["title"] as? String).orEmpty()
                        val startAt = (ev["start_at"] as? String)?.take(16).orEmpty()
                        val endAt = (ev["end_at"] as? String)?.take(16).orEmpty()
                        val timeLabel = (ev["start_at"] as? String)?.substring(11, 16).orEmpty()

                        Row(
                            modifier = Modifier
                                .padding(top = 14.dp)
                                .fillMaxWidth(),
                            verticalAlignment = Alignment.Top,
                        ) {
                            Column(
                                modifier = Modifier.width(56.dp),
                                horizontalAlignment = Alignment.End,
                            ) {
                                Text(
                                    text = timeLabel,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.75f),
                                )
                            }

                            Spacer(Modifier.width(12.dp))

                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                Canvas(modifier = Modifier.width(10.dp).height(10.dp)) {
                                    drawCircle(color = primaryColor)
                                }
                                if (idx != ds.data.events.lastIndex) {
                                    Canvas(modifier = Modifier.width(2.dp).height(44.dp)) {
                                        drawLine(
                                            color = lineColor,
                                            start = Offset(1f, 0f),
                                            end = Offset(1f, size.height),
                                            strokeWidth = 2f,
                                            cap = StrokeCap.Round,
                                        )
                                    }
                                } else {
                                    Spacer(Modifier.height(44.dp))
                                }
                            }

                            Spacer(Modifier.width(12.dp))

                            Surface(
                                modifier = Modifier.weight(1f),
                                shape = RoundedCornerShape(16.dp),
                                color = MaterialTheme.colorScheme.surface,
                                tonalElevation = 1.dp,
                                shadowElevation = 0.dp,
                                border = BorderStroke(
                                    1.dp,
                                    MaterialTheme.colorScheme.outline.copy(alpha = 0.1f),
                                ),
                            ) {
                                Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
                                    Text(title, style = MaterialTheme.typography.bodyLarge)
                                    Text(
                                        text = "$startAt ~ $endAt",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.65f),
                                        modifier = Modifier.padding(top = 4.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun MonthHeader(month: YearMonth, onPrev: () -> Unit, onNext: () -> Unit) {
    Surface(
        modifier = Modifier
            .padding(top = 16.dp)
            .fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f),
    ) {
        Row(
            modifier = Modifier.padding(vertical = 2.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onPrev) {
                Icon(
                    Icons.AutoMirrored.Rounded.KeyboardArrowLeft,
                    contentDescription = "이전 달",
                )
            }
            Text(
                "${month.year}년 ${month.monthValue}월",
                style = MaterialTheme.typography.titleMedium,
            )
            IconButton(onClick = onNext) {
                Icon(
                    Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                    contentDescription = "다음 달",
                )
            }
        }
    }
}

@Composable
private fun CalendarGrid(
    month: YearMonth,
    countsByDay: Map<LocalDate, Int>,
    selectedDate: LocalDate,
    onSelect: (LocalDate) -> Unit,
    contentPadding: PaddingValues = PaddingValues(0.dp),
) {
    val first = month.atDay(1)
    val firstDow = first.dayOfWeek
    val offset = firstDow.value % 7
    val daysInMonth = month.lengthOfMonth()

    Column(modifier = Modifier.padding(contentPadding)) {
        val labels = listOf("일", "월", "화", "수", "목", "금", "토")
        Row(
            modifier = Modifier
                .padding(top = 4.dp)
                .fillMaxWidth(),
        ) {
            labels.forEach { label ->
                Text(
                    label,
                    modifier = Modifier.weight(1f),
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }

        val totalCells = ((offset + daysInMonth + 6) / 7) * 7
        var dayNum = 1 - offset
        repeat(totalCells / 7) {
            Row(modifier = Modifier.fillMaxWidth()) {
                repeat(7) {
                    val cellDate = runCatching { month.atDay(dayNum) }.getOrNull()
                    val inMonth = dayNum in 1..daysInMonth
                    val count = if (cellDate != null) (countsByDay[cellDate] ?: 0) else 0
                    val isSelected = cellDate == selectedDate
                    val bg = when {
                        !inMonth -> Color.Transparent
                        isSelected -> MaterialTheme.colorScheme.primary.copy(alpha = 0.18f)
                        count >= 4 -> MaterialTheme.colorScheme.primary.copy(alpha = 0.10f)
                        count >= 1 -> MaterialTheme.colorScheme.primary.copy(alpha = 0.06f)
                        else -> Color.Transparent
                    }

                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .aspectRatio(1f)
                            .padding(2.dp)
                            .background(bg)
                            .then(
                                if (inMonth && cellDate != null) Modifier.clickable { onSelect(cellDate) } else Modifier,
                            )
                            .padding(6.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = if (inMonth) dayNum.toString() else "",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground,
                        )
                        Text(
                            text = if (inMonth && count > 0) "●".repeat(minOf(3, count)) else "",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.primary,
                        )
                    }
                    dayNum++
                }
            }
        }

        Spacer(Modifier.padding(4.dp))
        Text(
            text = "점이 많을수록 일정 밀도가 높은 날이에요.",
            style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.padding(top = 6.dp),
            color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.7f),
        )
    }
}

@Composable
private fun DayInlineLoading(message: String, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        CircularProgressIndicator(
            modifier = Modifier.size(22.dp),
            strokeWidth = 2.dp,
            color = MaterialTheme.colorScheme.primary,
        )
        Text(
            message,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun DayErrorBanner(message: String, modifier: Modifier = Modifier) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.errorContainer,
    ) {
        Text(
            message,
            modifier = Modifier.padding(16.dp),
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onErrorContainer,
        )
    }
}

@Composable
private fun DayEmptyTimelineCard(modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .padding(top = 16.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .border(
                width = 1.dp,
                color = MaterialTheme.colorScheme.outline.copy(alpha = 0.12f),
                shape = RoundedCornerShape(20.dp),
            )
            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f))
            .padding(horizontal = 20.dp, vertical = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(
            imageVector = Icons.Rounded.EventAvailable,
            contentDescription = null,
            modifier = Modifier.size(40.dp),
            tint = MaterialTheme.colorScheme.primary.copy(alpha = 0.85f),
        )
        Spacer(Modifier.height(12.dp))
        Text("오늘은 비어 있어요.", style = MaterialTheme.typography.titleMedium)
        Text(
            text = "일정이 생기면 여기에 타임라인으로 보여드릴게요.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 6.dp),
            textAlign = TextAlign.Center,
        )
    }
}
