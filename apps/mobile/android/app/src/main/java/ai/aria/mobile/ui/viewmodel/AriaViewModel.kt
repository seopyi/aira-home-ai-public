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

data class TodayHomeSnapshot(
    val eventCount: Int,
    val taskCount: Int,
    val alarmCount: Int,
    val scheduleLine: String,
    val remindersLine: String,
    val notesLine: String,
)

class AriaViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _replyState = MutableStateFlow<UiState<Map<String, Any?>>>(UiState.Idle)
    val replyState: StateFlow<UiState<Map<String, Any?>>> = _replyState

    private val _receipts = MutableStateFlow<List<ReceiptCard>>(emptyList())
    val receipts: StateFlow<List<ReceiptCard>> = _receipts

    private val _todayLine = MutableStateFlow("")
    val todayLine: StateFlow<String> = _todayLine

    private val _homeSnapshot = MutableStateFlow<TodayHomeSnapshot?>(null)
    val homeSnapshot: StateFlow<TodayHomeSnapshot?> = _homeSnapshot

    private val _homeStatusMessage = MutableStateFlow("ARIA와 연결하는 중이에요.")
    val homeStatusMessage: StateFlow<String> = _homeStatusMessage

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
                    subtitle = answer.ifBlank { "ARIA 응답을 확인해보세요." },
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
                val snap = buildHomeSnapshot(today)
                _homeSnapshot.value = snap
                _homeStatusMessage.value = emotionalStatus(snap)
                _todayLine.value =
                    "일정 ${snap.eventCount}건 · 작업 ${snap.taskCount}건 · 알림 ${snap.alarmCount}건"
            } catch (_: Exception) {
                // Keep previous line
            }
        }
    }

    fun toggleListening() {
        _isListening.value = !_isListening.value
    }

    private fun buildHomeSnapshot(today: Map<String, Any?>): TodayHomeSnapshot {
        val events = (today["events"] as? List<*>)?.mapNotNull { it as? Map<*, *> } ?: emptyList()
        val tasks = (today["tasks"] as? List<*>)?.mapNotNull { it as? Map<*, *> } ?: emptyList()
        val alarms = (today["alarms"] as? List<*>)?.mapNotNull { it as? Map<*, *> } ?: emptyList()

        val eventTitles = events.mapNotNull { (it["title"] as? String)?.trim()?.takeIf { t -> t.isNotEmpty() } }.take(3)
        val taskTitles = tasks.mapNotNull { (it["title"] as? String)?.trim()?.takeIf { t -> t.isNotEmpty() } }.take(3)
        val alarmTitles = alarms.mapNotNull {
            ((it["title"] as? String) ?: (it["label"] as? String))?.trim()?.takeIf { t -> t.isNotEmpty() }
        }.take(3)

        val scheduleLine = when {
            eventTitles.isEmpty() -> "오늘 잡힌 일정이 없어요."
            else -> eventTitles.joinToString(" · ")
        }
        val remindersLine = when {
            alarmTitles.isNotEmpty() -> alarmTitles.joinToString(" · ")
            alarms.isNotEmpty() -> "알림 ${alarms.size}개가 있어요."
            else -> "대기 중인 알림이 없어요."
        }
        val notesLine = when {
            taskTitles.isNotEmpty() -> taskTitles.take(2).joinToString(" · ")
            else -> "지금 적어두면 ARIA가 이어서 챙겨줄게요."
        }

        return TodayHomeSnapshot(
            eventCount = events.size,
            taskCount = tasks.size,
            alarmCount = alarms.size,
            scheduleLine = scheduleLine,
            remindersLine = remindersLine,
            notesLine = notesLine,
        )
    }

    private fun emotionalStatus(s: TodayHomeSnapshot): String = when {
        s.eventCount > 0 -> "오늘 일정이 ${s.eventCount}개 있어요."
        s.taskCount > 5 -> "할 일이 조금 많아 보여요. 천천히 같이 정리해볼게요."
        s.taskCount in 1..5 && s.eventCount == 0 -> "지금은 ARIA가 오늘 흐름을 정리해두었어요."
        s.alarmCount > 0 && s.eventCount == 0 && s.taskCount == 0 ->
            "알림이 ${s.alarmCount}개 조용히 기다리고 있어요."
        s.taskCount == 0 && s.eventCount == 0 && s.alarmCount == 0 ->
            "오늘은 비교적 여유로운 하루예요."
        else -> "AI가 오늘 상태를 정리하고 있어요."
    }
}
