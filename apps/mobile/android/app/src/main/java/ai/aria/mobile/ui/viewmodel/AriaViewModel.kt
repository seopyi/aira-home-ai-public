package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

data class ReceiptCard(
    val title: String,
    val subtitle: String? = null,
    val payload: Map<String, Any?>? = null,
)

class AriaViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _replyState = MutableStateFlow<UiState<Map<String, Any?>>>(UiState.Idle)
    val replyState: StateFlow<UiState<Map<String, Any?>>> = _replyState

    private val _receipts = MutableStateFlow<List<ReceiptCard>>(emptyList())
    val receipts: StateFlow<List<ReceiptCard>> = _receipts

    private val _todayLine = MutableStateFlow<String>("")
    val todayLine: StateFlow<String> = _todayLine

    private val _isListening = MutableStateFlow(false)
    val isListening: StateFlow<Boolean> = _isListening

    fun send(text: String) {
        val trimmed = text.trim()
        if (trimmed.isBlank()) return

        _replyState.value = UiState.Loading
        viewModelScope.launch {
            try {
                val result = repo.assistantRespond(trimmed)
                val intent = (result["intent"] as? String).orEmpty()
                val handled = (result["handled"] as? Boolean) ?: false
                val answer = (result["answer"] as? String).orEmpty()

                val title = when {
                    handled && intent.isNotBlank() -> "처리됨: $intent"
                    handled -> "처리됨"
                    else -> "미처리"
                }

                val newCard = ReceiptCard(
                    title = title,
                    subtitle = answer.ifBlank { "ARIA 응답을 확인하세요." },
                    payload = result,
                )
                _receipts.value = listOf(newCard) + _receipts.value
                _replyState.value = UiState.Success(result)
            } catch (e: Exception) {
                _replyState.value = UiState.Error(e.message ?: "응답을 받지 못했어요.")
            }
        }
    }

    fun refreshTodayLine() {
        viewModelScope.launch {
            try {
                val today = repo.today()
                val events = (today["events"] as? List<*>)?.size ?: 0
                val tasks = (today["tasks"] as? List<*>)?.size ?: 0
                val alarms = (today["alarms"] as? List<*>)?.size ?: 0
                _todayLine.value = "일정 $events · 할 일 $tasks · 알람 $alarms"
            } catch (_: Exception) {
                // Keep previous line
            }
        }
    }

    fun toggleListening() {
        _isListening.value = !_isListening.value
    }
}

