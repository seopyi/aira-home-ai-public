package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class CalendarViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<List<Map<String, Any?>>>>(UiState.Idle)
    val state: StateFlow<UiState<List<Map<String, Any?>>>> = _state

    fun loadNext7Days() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                _state.value = UiState.Success(repo.listEventsNextDays(days = 7))
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "캘린더 일정을 불러오지 못했어요.")
            }
        }
    }
}

