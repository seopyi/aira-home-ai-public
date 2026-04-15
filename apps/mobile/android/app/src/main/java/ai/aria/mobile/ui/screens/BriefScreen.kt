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
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.components.AriaCard
import ai.aria.mobile.ui.components.AriaScreenHeader
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.BriefViewModel

@Composable
fun BriefScreen(
    contentPadding: PaddingValues,
    vm: BriefViewModel = viewModel(),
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
            title = "브리핑",
            subtitle = "채팅이 아니라, 듣고 실행하는 카드로 봐요.",
        )

        when (val s = state) {
            UiState.Idle, UiState.Loading -> Text("불러오는 중…", modifier = Modifier.padding(top = 14.dp))
            is UiState.Error -> Text(s.message, modifier = Modifier.padding(top = 14.dp))
            is UiState.Success -> {
                BriefCard(
                    title = "오늘 브리핑",
                    text = s.data.today,
                    modifier = Modifier.padding(top = 14.dp),
                    onRefresh = vm::refresh,
                )
                BriefCard(
                    title = "외출 브리핑",
                    text = s.data.leave,
                    modifier = Modifier.padding(top = 12.dp),
                    onRefresh = vm::refresh,
                )
                BriefCard(
                    title = "취침 브리핑",
                    text = s.data.sleep,
                    modifier = Modifier.padding(top = 12.dp),
                    onRefresh = vm::refresh,
                )

                Text(
                    text = "다음 단계: 재생 버튼(TTS) + ‘할 일로 만들기/알람 추가/짧게 다시’ 액션을 붙입니다.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onBackground.copy(alpha = 0.7f),
                    modifier = Modifier.padding(top = 14.dp),
                )
            }
        }
    }
}

@Composable
private fun BriefCard(
    title: String,
    text: String,
    modifier: Modifier = Modifier,
    onRefresh: () -> Unit,
) {
    AriaCard(title = title, modifier = modifier) {
        Text(
            text = text.ifBlank { "아직 내용이 없어요." },
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.9f),
        )
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Button(onClick = { /* TODO: TTS */ }) { Text("듣기(준비중)") }
            Spacer(Modifier.padding(6.dp))
            Button(onClick = onRefresh, modifier = Modifier.padding(start = 8.dp)) { Text("새로고침") }
        }
    }
}

