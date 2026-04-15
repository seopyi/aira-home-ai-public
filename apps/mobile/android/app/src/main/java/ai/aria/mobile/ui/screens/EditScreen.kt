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
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.viewmodel.AriaViewModel

@Composable
fun EditScreen(
    contentPadding: PaddingValues,
    vm: AriaViewModel = viewModel(),
) {
    var cmd by remember { mutableStateOf("") }
    val receipts by vm.receipts.collectAsState()

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        Text("EDIT", style = MaterialTheme.typography.titleLarge)
        Text(
            text = "외출 중 무음 상황을 위한 빠른 수정. 짧게 입력해도 ARIA가 처리하고 카드로 남겨요.",
            modifier = Modifier.padding(top = 8.dp),
        )

        Row(modifier = Modifier.padding(top = 16.dp).fillMaxWidth()) {
            OutlinedTextField(
                value = cmd,
                onValueChange = { cmd = it },
                label = { Text("예: 회의 30분 미뤄 / 내일 7시 알람") },
                modifier = Modifier.weight(1f),
                singleLine = true,
            )
            Spacer(Modifier.padding(6.dp))
            Button(
                onClick = {
                    vm.send(cmd)
                    cmd = ""
                },
                modifier = Modifier.padding(start = 8.dp),
            ) {
                Text("적용")
            }
        }

        Text("최근 처리 결과", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 20.dp))
        receipts.take(6).forEach { card ->
            Text("• ${card.title}", modifier = Modifier.padding(top = 10.dp))
        }
    }
}

