package ai.aria.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.TodayViewModel

@Composable
fun HomeScreen(
    contentPadding: PaddingValues,
    vm: TodayViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.refresh()
    }

    when (val s = state) {
        UiState.Idle -> CenterMessage(contentPadding, "홈", "불러오는 중…")
        UiState.Loading -> CenterMessage(contentPadding, "홈", "불러오는 중…")
        is UiState.Error -> CenterMessage(contentPadding, "홈", s.message, actionLabel = "다시 시도", onAction = vm::refresh)
        is UiState.Success -> {
            val date = (s.data["date"] as? String).orEmpty()
            val waterCups = (s.data["water_cups"] as? Number)?.toInt() ?: 0
            val condition = (s.data["condition"] as? Map<*, *>) ?: emptyMap<Any, Any>()
            val conditionLabel = (condition["label"] as? String).orEmpty()
            val conditionTotal = (condition["total"] as? Number)?.toInt()
            val advice = (condition["advice"] as? String).orEmpty()

            val events = (s.data["events"] as? List<*>)?.size ?: 0
            val tasks = (s.data["tasks"] as? List<*>)?.size ?: 0
            val alarms = (s.data["alarms"] as? List<*>)?.size ?: 0

            Column(
                modifier = Modifier
                    .padding(contentPadding)
                    .padding(16.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Text("오늘: $date", style = MaterialTheme.typography.titleLarge)
                Text(
                    text = "일정 ${events}개 · 할 일 ${tasks}개 · 대기 알람 ${alarms}개",
                    modifier = Modifier.padding(top = 8.dp),
                )

                Spacer(Modifier.height(16.dp))
                Text("컨디션", style = MaterialTheme.typography.titleMedium)
                Text(
                    text = buildString {
                        if (conditionTotal != null) append("${conditionTotal}점 ")
                        if (conditionLabel.isNotBlank()) append("($conditionLabel)")
                    }.ifBlank { "아직 계산 정보가 없어요." },
                    modifier = Modifier.padding(top = 6.dp),
                )
                if (advice.isNotBlank()) {
                    Text(text = advice, modifier = Modifier.padding(top = 6.dp))
                }

                Spacer(Modifier.height(16.dp))
                Text("수분", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier
                        .padding(top = 6.dp)
                        .fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text("오늘 물 ${waterCups}잔")
                    Button(onClick = vm::addWater) { Text("물 +1") }
                }
            }
        }
    }
}

