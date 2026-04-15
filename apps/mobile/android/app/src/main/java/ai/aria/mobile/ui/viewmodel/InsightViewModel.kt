package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class InsightViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<Map<String, Any?>>>(UiState.Idle)
    val state: StateFlow<UiState<Map<String, Any?>>> = _state

    fun refresh() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                val condition = repo.conditionToday()
                val sleep = repo.sleepStats(days = 7)
                val today = repo.today()
                val waterCups = (today["water_cups"] as? Number)?.toInt() ?: 0

                val payload = mapOf(
                    "condition_total" to ((condition["total"] as? Number)?.toInt()),
                    "condition_label" to (condition["label"] as? String),
                    "avg_sleep" to (sleep["avg_sleep_hours"]?.toString() ?: sleep["avg_hours"]?.toString()),
                    "water_cups" to waterCups,
                )
                _state.value = UiState.Success(payload)
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "인사이트를 불러오지 못했어요.")
            }
        }
    }
}

