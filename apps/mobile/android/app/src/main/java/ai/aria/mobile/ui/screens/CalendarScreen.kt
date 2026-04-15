package ai.aria.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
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
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.aria.mobile.ui.state.UiState
import ai.aria.mobile.ui.viewmodel.CalendarViewModel

@Composable
fun CalendarScreen(
    contentPadding: PaddingValues,
    vm: CalendarViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.loadNext7Days()
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .padding(16.dp)
            .verticalScroll(rememberScrollState()),
    ) {
        Text("캘린더", style = MaterialTheme.typography.titleLarge)
        Text(
            text = "스캐폴딩 단계: 우선 7일치 이벤트 리스트를 보여줘요. 다음 단계에서 월간 그리드/일간 타임라인으로 확장합니다.",
            modifier = Modifier.padding(top = 8.dp),
        )

        when (val s = state) {
            UiState.Idle -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            UiState.Loading -> Text("불러오는 중…", modifier = Modifier.padding(top = 12.dp))
            is UiState.Error -> Text(s.message, modifier = Modifier.padding(top = 12.dp))
            is UiState.Success -> {
                if (s.data.isEmpty()) {
                    Text("예정된 일정이 없어요.", modifier = Modifier.padding(top = 12.dp))
                } else {
                    s.data.forEach { ev ->
                        val title = (ev["title"] as? String).orEmpty()
                        val start = (ev["start_at"] as? String)?.take(16).orEmpty()
                        val end = (ev["end_at"] as? String)?.take(16).orEmpty()
                        val location = (ev["location"] as? String).orEmpty()
                        Text(
                            text = "• $start ~ $end  $title" + (if (location.isNotBlank()) " ($location)" else ""),
                            modifier = Modifier.padding(top = 10.dp),
                        )
                    }
                }
            }
        }
    }
}

