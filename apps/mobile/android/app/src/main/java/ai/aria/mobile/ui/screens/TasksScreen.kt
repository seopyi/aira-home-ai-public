package ai.aria.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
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
import ai.aria.mobile.ui.viewmodel.TasksViewModel

@Composable
fun TasksScreen(
    contentPadding: PaddingValues,
    vm: TasksViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()
    var newTask by remember { mutableStateOf("") }

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.refresh()
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .padding(16.dp),
    ) {
        Text("할 일", style = MaterialTheme.typography.titleLarge)

        Row(modifier = Modifier.padding(top = 12.dp).fillMaxWidth()) {
            OutlinedTextField(
                value = newTask,
                onValueChange = { newTask = it },
                label = { Text("할 일 추가") },
                modifier = Modifier.weight(1f),
                singleLine = true,
            )
            Spacer(Modifier.padding(6.dp))
            Button(
                onClick = {
                    vm.addTask(newTask)
                    newTask = ""
                },
                modifier = Modifier.padding(start = 8.dp),
            ) {
                Text("추가")
            }
        }

        when (val s = state) {
            UiState.Idle -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            UiState.Loading -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            is UiState.Error -> Text(s.message, modifier = Modifier.padding(top = 12.dp))
            is UiState.Success -> {
                LazyColumn(modifier = Modifier.padding(top = 12.dp)) {
                    items(s.data) { task ->
                        val id = (task["id"] as? String).orEmpty()
                        val title = (task["title"] as? String).orEmpty()
                        val dueAt = (task["due_at"] as? String)?.take(16).orEmpty()
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 8.dp),
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(title, style = MaterialTheme.typography.bodyLarge)
                                if (dueAt.isNotBlank()) {
                                    Text("마감: $dueAt", style = MaterialTheme.typography.bodySmall)
                                }
                            }
                            Button(onClick = { if (id.isNotBlank()) vm.complete(id) }) {
                                Text("완료")
                            }
                        }
                    }
                }
            }
        }
    }
}

