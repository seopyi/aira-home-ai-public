package ai.aria.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.SleepAlarmViewModel

@Composable
fun SleepAlarmScreen(
    contentPadding: PaddingValues,
    vm: SleepAlarmViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()
    var alarmAt by remember { mutableStateOf("") }
    var alarmTitle by remember { mutableStateOf("") }

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.refresh()
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .padding(16.dp)
            .verticalScroll(rememberScrollState()),
    ) {
        Text("수면/알람", style = MaterialTheme.typography.titleLarge)

        when (val s = state) {
            UiState.Idle -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            UiState.Loading -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            is UiState.Error -> Text(s.message, modifier = Modifier.padding(top = 12.dp))
            is UiState.Success -> {
                val avg = (s.data.sleepStats["avg_sleep_hours"] ?: s.data.sleepStats["avg_hours"])?.toString().orEmpty()
                if (avg.isNotBlank()) {
                    Text("최근 평균 수면: $avg", modifier = Modifier.padding(top = 10.dp))
                }

                Text("대기 중 알람: ${s.data.alarms.size}개", modifier = Modifier.padding(top = 16.dp))
                s.data.alarms.take(10).forEach { alarm ->
                    val title = (alarm["title"] as? String).orEmpty()
                    val at = (alarm["trigger_at"] as? String)?.take(16).orEmpty()
                    Text("• $at  $title", modifier = Modifier.padding(top = 8.dp))
                }

                Spacer(Modifier.padding(8.dp))
                Text("알람 추가(ISO)", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 16.dp))
                Text(
                    text = "예: 2026-04-14T07:30:00",
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(top = 6.dp),
                )
                OutlinedTextField(
                    value = alarmAt,
                    onValueChange = { alarmAt = it },
                    label = { Text("trigger_at") },
                    modifier = Modifier.padding(top = 8.dp).fillMaxWidth(),
                    singleLine = true,
                )
                OutlinedTextField(
                    value = alarmTitle,
                    onValueChange = { alarmTitle = it },
                    label = { Text("title") },
                    modifier = Modifier.padding(top = 8.dp).fillMaxWidth(),
                    singleLine = true,
                )
                Row(modifier = Modifier.padding(top = 8.dp)) {
                    Button(onClick = { vm.addAlarm(alarmAt, alarmTitle) }) { Text("추가") }
                    Spacer(Modifier.padding(6.dp))
                    Button(onClick = vm::refresh, modifier = Modifier.padding(start = 8.dp)) { Text("새로고침") }
                }
            }
        }
    }
}

