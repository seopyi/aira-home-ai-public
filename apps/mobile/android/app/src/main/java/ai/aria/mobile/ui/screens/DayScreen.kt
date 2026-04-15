package ai.aria.mobile.ui.screens

import androidx.compose.foundation.background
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.Canvas
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.components.AriaCard
import ai.aria.mobile.ui.components.AriaScreenHeader
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.DayViewModel
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.YearMonth
import java.time.format.DateTimeFormatter

private enum class DayMode { Timeline, Calendar }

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
            title = "하루",
            subtitle = "ARIA가 자동으로 쌓아둔 하루를 타임라인/캘린더로 확인해요.",
        )

        Row(
            modifier = Modifier
                .padding(top = 14.dp)
                .fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            OutlinedButton(onClick = { mode = DayMode.Timeline }, modifier = Modifier.weight(1f)) {
                Text(if (mode == DayMode.Timeline) "타임라인" else "타임라인")
            }
            OutlinedButton(onClick = { mode = DayMode.Calendar }, modifier = Modifier.weight(1f)) {
                Text(if (mode == DayMode.Calendar) "캘린더" else "캘린더")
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
                UiState.Idle, UiState.Loading -> Text("캘린더 불러오는 중…", modifier = Modifier.padding(top = 12.dp))
                is UiState.Error -> Text(ms.message, modifier = Modifier.padding(top = 12.dp))
                is UiState.Success -> {
                    CalendarGrid(
                        month = ms.data.month,
                        countsByDay = ms.data.countsByDay,
                        selectedDate = selected,
                        onSelect = {
                            vm.selectDate(it)
                            mode = DayMode.Timeline
                        },
                    )
                }
            }
        }

        Text(
            text = selected.format(DateTimeFormatter.ISO_LOCAL_DATE),
            style = MaterialTheme.typography.titleMedium,
            modifier = Modifier.padding(top = 18.dp),
        )

        when (val ds = dayState) {
            UiState.Idle, UiState.Loading -> Text("불러오는 중…", modifier = Modifier.padding(top = 10.dp))
            is UiState.Error -> Text(ds.message, modifier = Modifier.padding(top = 10.dp))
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

                    AriaCard(modifier = Modifier.padding(top = 12.dp), title = "오늘") {
                        Text(
                            text = "할 일 ${tasks}개 · 대기 알람 ${alarms}개 · 물 ${water}잔",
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
                    Text("이 날엔 일정이 없어요.", modifier = Modifier.padding(top = 10.dp))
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
                                            start = androidx.compose.ui.geometry.Offset(1f, 0f),
                                            end = androidx.compose.ui.geometry.Offset(1f, size.height),
                                            strokeWidth = 2f,
                                            cap = StrokeCap.Round,
                                        )
                                    }
                                } else {
                                    Spacer(Modifier.height(44.dp))
                                }
                            }

                            Spacer(Modifier.width(12.dp))

                            Column(modifier = Modifier.weight(1f)) {
                                Text(title, style = MaterialTheme.typography.bodyLarge)
                                Text(
                                    text = "$startAt ~ $endAt",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.7f),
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

@Composable
private fun MonthHeader(month: YearMonth, onPrev: () -> Unit, onNext: () -> Unit) {
    Row(
        modifier = Modifier
            .padding(top = 14.dp)
            .fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = "◀",
            modifier = Modifier
                .clickable(onClick = onPrev)
                .padding(8.dp),
        )
        Text("${month.year}년 ${month.monthValue}월", style = MaterialTheme.typography.titleMedium)
        Text(
            text = "▶",
            modifier = Modifier
                .clickable(onClick = onNext)
                .padding(8.dp),
        )
    }
}

@Composable
private fun CalendarGrid(
    month: YearMonth,
    countsByDay: Map<LocalDate, Int>,
    selectedDate: LocalDate,
    onSelect: (LocalDate) -> Unit,
) {
    val first = month.atDay(1)
    val firstDow = first.dayOfWeek
    val offset = ((firstDow.value % 7)) // Sunday=0
    val daysInMonth = month.lengthOfMonth()

    val labels = listOf("일", "월", "화", "수", "목", "금", "토")
    Row(modifier = Modifier.padding(top = 12.dp).fillMaxWidth()) {
        labels.forEach { lab ->
            Text(lab, modifier = Modifier.weight(1f), textAlign = TextAlign.Center, style = MaterialTheme.typography.bodySmall)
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
                        text = if (inMonth && count > 0) "•".repeat(minOf(3, count)) else "",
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
        text = "점(•)은 일정 밀도 표시예요.",
        style = MaterialTheme.typography.bodySmall,
        modifier = Modifier.padding(top = 6.dp),
        color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.7f),
    )
}

