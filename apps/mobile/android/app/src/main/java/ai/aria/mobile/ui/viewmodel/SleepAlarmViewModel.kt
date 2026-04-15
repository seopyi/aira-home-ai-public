package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class SleepAlarmData(
    val alarms: List<Map<String, Any?>>,
    val sleep: List<Map<String, Any?>>,
    val sleepStats: Map<String, Any?>,
)

class SleepAlarmViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<SleepAlarmData>>(UiState.Idle)
    val state: StateFlow<UiState<SleepAlarmData>> = _state

    fun refresh() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                val alarms = repo.listAlarms()
                val sleep = repo.listSleep(days = 7)
                val stats = repo.sleepStats(days = 7)
                _state.value = UiState.Success(SleepAlarmData(alarms = alarms, sleep = sleep, sleepStats = stats))
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "수면/알람 정보를 불러오지 못했어요.")
            }
        }
    }

    fun addAlarm(triggerAtIso: String, title: String) {
        if (triggerAtIso.isBlank() || title.isBlank()) return
        viewModelScope.launch {
            try {
                repo.createAlarm(triggerAt = triggerAtIso.trim(), title = title.trim())
                refresh()
            } catch (_: Exception) {
                // ignore on skeleton
            }
        }
    }
}

