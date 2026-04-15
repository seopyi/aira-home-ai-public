package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class TasksViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<List<Map<String, Any?>>>>(UiState.Idle)
    val state: StateFlow<UiState<List<Map<String, Any?>>>> = _state

    fun refresh() {
        _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                _state.value = UiState.Success(repo.listTasks(includeCompleted = false))
            } catch (e: Exception) {
                _state.value = UiState.Error(e.message ?: "할 일을 불러오지 못했어요.")
            }
        }
    }

    fun addTask(title: String) {
        if (title.isBlank()) return
        viewModelScope.launch {
            try {
                repo.createTask(title = title.trim())
                refresh()
            } catch (_: Exception) {
                // ignore on skeleton
            }
        }
    }

    fun complete(taskId: String) {
        viewModelScope.launch {
            try {
                repo.completeTask(taskId)
                refresh()
            } catch (_: Exception) {
                // ignore on skeleton
            }
        }
    }
}

