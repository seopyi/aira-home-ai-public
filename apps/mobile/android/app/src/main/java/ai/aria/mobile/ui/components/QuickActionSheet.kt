package ai.aria.mobile.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Alarm
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.WaterDrop
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Composable
fun QuickActionSheet(
    onAddTask: (String) -> Unit,
    onAddAlarmIso: (String, String) -> Unit,
    onAddWater: () -> Unit,
) {
    var task by remember { mutableStateOf("") }
    var alarmAt by remember { mutableStateOf("") }
    var alarmTitle by remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text("빠른 추가", style = MaterialTheme.typography.titleMedium)

        AriaCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(imageVector = Icons.Rounded.CheckCircle, contentDescription = null)
                Text("할 일", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 8.dp))
            }
            OutlinedTextField(
                value = task,
                onValueChange = { task = it },
                label = { Text("예: 서류 제출") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
            )
            Button(
                onClick = {
                    onAddTask(task)
                    task = ""
                },
            ) { Text("추가") }
        }

        AriaCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(imageVector = Icons.Rounded.Alarm, contentDescription = null)
                Text("알람", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 8.dp))
            }
            Text(
                text = "형식: 2026-04-14T07:30:00",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.7f),
            )
            OutlinedTextField(
                value = alarmAt,
                onValueChange = { alarmAt = it },
                label = { Text("시간(ISO)") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
            )
            OutlinedTextField(
                value = alarmTitle,
                onValueChange = { alarmTitle = it },
                label = { Text("제목") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { onAddAlarmIso(alarmAt, alarmTitle) }) { Text("추가") }
                Spacer(Modifier.padding(0.dp))
            }
        }

        AriaCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(imageVector = Icons.Rounded.WaterDrop, contentDescription = null)
                Text("물", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 8.dp))
            }
            Button(onClick = onAddWater) { Text("물 +1") }
        }
    }
}

