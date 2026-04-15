package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class BriefData(
    val today: String,
    val leave: String,
    val sleep: String,
)

class BriefViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<BriefData>>(UiState.Idle)
    val state: StateFlow<UiState<BriefData>> = _state

    fun refresh() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                val today = repo.briefingToday()
                val leave = repo.briefingLeave()
                val sleep = repo.briefingSleep()

                _state.value = UiState.Success(
                    BriefData(
                        today = (today["briefing"] as? String).orEmpty(),
                        leave = (leave["briefing"] as? String).orEmpty(),
                        sleep = (sleep["briefing"] as? String).orEmpty(),
                    ),
                )
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "브리핑을 불러오지 못했어요.")
            }
        }
    }
}

