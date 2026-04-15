package ai.aria.mobile.ui.screens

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
import ai.aria.mobile.ui.viewmodel.BriefingViewModel

@Composable
fun BriefingScreen(
    contentPadding: PaddingValues,
    vm: BriefingViewModel = viewModel(),
) {
    val state by vm.state.collectAsState()

    LaunchedEffect(Unit) {
        if (state is UiState.Idle) vm.refresh()
    }

    when (val s = state) {
        UiState.Idle -> CenterMessage(contentPadding, "브리핑", "불러오는 중…")
        UiState.Loading -> CenterMessage(contentPadding, "브리핑", "불러오는 중…")
        is UiState.Error -> CenterMessage(contentPadding, "브리핑", s.message, actionLabel = "다시 시도", onAction = vm::refresh)
        is UiState.Success -> {
            val briefing = (s.data["briefing"] as? String).orEmpty()
            val checkedAt = (s.data["checked_at"] as? String).orEmpty()
            Text(
                text = "오늘 브리핑\n$checkedAt\n\n$briefing",
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier
                    .padding(contentPadding)
                    .padding(16.dp)
                    .verticalScroll(rememberScrollState()),
            )
        }
    }
}

