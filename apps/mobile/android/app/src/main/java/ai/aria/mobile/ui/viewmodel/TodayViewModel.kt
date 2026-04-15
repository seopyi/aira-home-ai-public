package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class TodayViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<Map<String, Any?>>>(UiState.Idle)
    val state: StateFlow<UiState<Map<String, Any?>>> = _state

    fun refresh() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                _state.value = UiState.Success(repo.today())
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "오늘 데이터를 불러오지 못했어요.")
            }
        }
    }

    fun addWater() {
        viewModelScope.launch {
            try {
                repo.addWater()
                refresh()
            } catch (_: Exception) {
                // ignore on skeleton
            }
        }
    }
}

