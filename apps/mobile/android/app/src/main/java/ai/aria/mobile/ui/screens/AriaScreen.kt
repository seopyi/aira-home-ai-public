package ai.aria.mobile.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.EditNote
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.components.AriaCard
import ai.aria.mobile.ui.components.AriaPill
import ai.aria.mobile.ui.components.AriaScreenHeader
import ai.aria.mobile.ui.components.QuickActionSheet
import ai.aria.mobile.ui.components.VoiceOrb
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.AriaViewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AriaScreen(
    contentPadding: PaddingValues,
    vm: AriaViewModel = viewModel(),
) {
    val replyState by vm.replyState.collectAsState()
    val receipts by vm.receipts.collectAsState()
    val todayLine by vm.todayLine.collectAsState()
    val isListening by vm.isListening.collectAsState()
    var input by remember { mutableStateOf("") }
    var textMode by remember { mutableStateOf(false) }
    var showSheet by remember { mutableStateOf(false) }
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val haptics = LocalHapticFeedback.current

    LaunchedEffect(Unit) {
        vm.refreshTodayLine()
    }

    if (showSheet) {
        ModalBottomSheet(
            onDismissRequest = { showSheet = false },
            sheetState = sheetState,
        ) {
            QuickActionSheet(
                onAddTask = { title ->
                    vm.send("오늘 할 일 추가: $title")
                    vm.refreshTodayLine()
                    showSheet = false
                },
                onAddAlarmIso = { at, title ->
                    vm.send("$at 에 $title 알람")
                    vm.refreshTodayLine()
                    showSheet = false
                },
                onAddWater = {
                    vm.send("물 한 잔 기록")
                    vm.refreshTodayLine()
                    showSheet = false
                },
            )
        }
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        AriaScreenHeader(title = "ARIA")

        Row(
            modifier = Modifier
                .padding(top = 14.dp)
                .fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = if (todayLine.isBlank()) "오늘 요약" else todayLine,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.75f),
            )
            AriaPill(
                text = when (replyState) {
                    UiState.Idle -> "대기"
                    UiState.Loading -> "연결 중"
                    is UiState.Error -> "오류"
                    is UiState.Success -> "완료"
                },
            )
        }

        // Hero: 큰 보이스 오브젝트
        Row(
            modifier = Modifier
                .padding(top = 18.dp)
                .fillMaxWidth(),
            horizontalArrangement = Arrangement.Center,
        ) {
            VoiceOrb(
                idle = (replyState !is UiState.Loading) && !isListening,
                modifier = Modifier.clickable {
                    haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    vm.toggleListening()
                },
            )
        }

        Text(
            text = "지금 중요한 것",
            style = MaterialTheme.typography.titleMedium,
            modifier = Modifier.padding(top = 18.dp),
        )
        Text(
            text = "짧게 말하거나, 한 줄로 고쳐요.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.75f),
            modifier = Modifier.padding(top = 6.dp),
        )

        Row(
            modifier = Modifier
                .padding(top = 14.dp)
                .fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Button(onClick = { vm.send("오늘 브리핑") }, modifier = Modifier.weight(1f)) { Text("브리핑") }
            Button(onClick = { vm.send("오늘 일정 다시 짜줘") }, modifier = Modifier.weight(1f)) { Text("재계획") }
        }

        Row(
            modifier = Modifier
                .padding(top = 10.dp)
                .fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Button(onClick = { showSheet = true }) {
                Icon(imageVector = Icons.Rounded.Add, contentDescription = null)
                Spacer(Modifier.padding(3.dp))
                Text("추가")
            }
            Button(onClick = { textMode = !textMode }) {
                Icon(imageVector = Icons.Rounded.EditNote, contentDescription = null)
                Spacer(Modifier.padding(3.dp))
                Text(if (textMode) "닫기" else "텍스트")
            }
        }

        AnimatedVisibility(visible = textMode) {
            Column {
                Spacer(Modifier.height(6.dp))
                Row(
                    modifier = Modifier
                        .padding(top = 8.dp)
                        .fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedTextField(
                        value = input,
                        onValueChange = { input = it },
                        label = { Text("한 줄로 요청") },
                        modifier = Modifier.weight(1f),
                        singleLine = true,
                    )
                    Spacer(Modifier.padding(6.dp))
                    Button(
                        onClick = {
                            vm.send(input)
                            input = ""
                            vm.refreshTodayLine()
                        },
                        modifier = Modifier.padding(start = 8.dp),
                    ) {
                        Icon(imageVector = Icons.Rounded.Mic, contentDescription = null)
                        Spacer(Modifier.padding(3.dp))
                        Text("전송")
                    }
                }
            }
        }

        Text("최근 활동", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 16.dp))
        if (receipts.isNotEmpty()) {
            receipts.take(2).forEach { card ->
                AriaCard(modifier = Modifier.padding(top = 10.dp)) {
                    Text(card.title, style = MaterialTheme.typography.bodyLarge)
                    if (!card.subtitle.isNullOrBlank()) {
                        Text(
                            card.subtitle!!,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f),
                            modifier = Modifier.padding(top = 6.dp),
                        )
                    }
                }
            }
        }
    }
}

