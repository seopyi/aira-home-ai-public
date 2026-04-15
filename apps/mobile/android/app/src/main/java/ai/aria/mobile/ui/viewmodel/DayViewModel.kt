package ai.aria.mobile.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import ai.aria.mobile.data.AriaRepository
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.state.UiState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.YearMonth
import java.time.format.DateTimeFormatter

data class DayData(
    val date: LocalDate,
    val events: List<Map<String, Any?>>,
    val todaySummary: Map<String, Any?>? = null,
)

data class MonthDensity(
    val month: YearMonth,
    val countsByDay: Map<LocalDate, Int>,
)

class DayViewModel(
    private val repo: AriaRepository = AppContainer.repository,
) : ViewModel() {
    private val _selectedDate = MutableStateFlow(LocalDate.now())
    val selectedDate: StateFlow<LocalDate> = _selectedDate

    private val _dayState = MutableStateFlow<UiState<DayData>>(UiState.Idle)
    val dayState: StateFlow<UiState<DayData>> = _dayState

    private val _monthState = MutableStateFlow<UiState<MonthDensity>>(UiState.Idle)
    val monthState: StateFlow<UiState<MonthDensity>> = _monthState

    private val isoFormatter = DateTimeFormatter.ISO_LOCAL_DATE

    fun selectDate(date: LocalDate) {
        _selectedDate.value = date
        loadDay(date)
    }

    fun loadDay(date: LocalDate = _selectedDate.value) {
        _dayState.value = UiState.Loading
        viewModelScope.launch {
            try {
                val start = "${date.format(isoFormatter)}T00:00:00"
                val end = "${date.format(isoFormatter)}T23:59:59"
                val events = repo.listEventsRange(startDate = start, endDate = end)
                val summary = if (date == LocalDate.now()) repo.today() else null
                _dayState.value = UiState.Success(DayData(date = date, events = events, todaySummary = summary))
            } catch (e: Exception) {
                _dayState.value = UiState.Error(e.message ?: "하루 데이터를 불러오지 못했어요.")
            }
        }
    }

    fun loadMonth(month: YearMonth = YearMonth.from(_selectedDate.value)) {
        _monthState.value = UiState.Loading
        viewModelScope.launch {
            try {
                val first = month.atDay(1)
                val last = month.atEndOfMonth()
                val start = "${first.format(isoFormatter)}T00:00:00"
                val end = "${last.format(isoFormatter)}T23:59:59"
                val events = repo.listEventsRange(startDate = start, endDate = end)
                val counts = mutableMapOf<LocalDate, Int>()
                for (ev in events) {
                    val startAt = ev["start_at"] as? String ?: continue
                    val dayStr = startAt.take(10)
                    runCatching {
                        val d = LocalDate.parse(dayStr)
                        counts[d] = (counts[d] ?: 0) + 1
                    }
                }
                _monthState.value = UiState.Success(MonthDensity(month = month, countsByDay = counts))
            } catch (e: Exception) {
                _monthState.value = UiState.Error(e.message ?: "월간 캘린더를 불러오지 못했어요.")
            }
        }
    }
}

