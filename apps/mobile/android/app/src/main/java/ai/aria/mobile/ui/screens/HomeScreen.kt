package ai.aria.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.EditNote
import androidx.compose.material.icons.rounded.EventAvailable
import androidx.compose.material3.CenterAlignedTopAppBar
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.aria.mobile.ui.components.AriaPresenceOrb
import ai.aria.mobile.ui.viewmodel.AriaViewModel
import ai.aria.mobile.ui.viewmodel.TodayHomeSnapshot

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(
    contentPadding: PaddingValues,
    vm: AriaViewModel,
    onOpenSchedule: () -> Unit,
) {
    val snapshot by vm.homeSnapshot.collectAsState()
    val status by vm.homeStatusMessage.collectAsState()
    val receipts by vm.receipts.collectAsState()
    var showMemoSheet by remember { mutableStateOf(false) }
    val memoSheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)

    LaunchedEffect(Unit) {
        vm.refreshTodayLine()
    }

    if (showMemoSheet) {
        ModalBottomSheet(
            onDismissRequest = { showMemoSheet = false },
            sheetState = memoSheetState,
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            MemoQuickSheet(
                onSend = { text ->
                    vm.send(text)
                    vm.refreshTodayLine()
                    showMemoSheet = false
                },
                onDismiss = { showMemoSheet = false },
            )
        }
    }

    val voidTop = Color(0xFF04060C)
    val voidMid = Color(0xFF0A0F22)
    val voidDeep = Color(0xFF0D0818)

    Box(
        modifier = Modifier
            .padding(contentPadding)
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    colors = listOf(voidTop, voidMid, voidDeep),
                ),
            ),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState()),
        ) {
            CenterAlignedTopAppBar(
                title = {
                    Text(
                        text = "ARIA",
                        style = MaterialTheme.typography.titleLarge.copy(
                            letterSpacing = 3.5.sp,
                            fontWeight = FontWeight.Light,
                        ),
                        color = Color.White.copy(alpha = 0.92f),
                    )
                },
                colors = TopAppBarDefaults.centerAlignedTopAppBarColors(
                    containerColor = Color.Transparent,
                    scrolledContainerColor = Color.Transparent,
                    navigationIconContentColor = Color.White.copy(alpha = 0.85f),
                    titleContentColor = Color.White.copy(alpha = 0.92f),
                    actionIconContentColor = Color.White.copy(alpha = 0.85f),
                ),
            )

            Spacer(Modifier.height(28.dp))

            Box(
                modifier = Modifier.fillMaxWidth(),
                contentAlignment = Alignment.Center,
            ) {
                AriaPresenceOrb(diameter = 220.dp, calm = true)
            }

            Spacer(Modifier.height(28.dp))

            Text(
                text = status,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 32.dp),
                style = MaterialTheme.typography.bodyLarge,
                color = Color.White.copy(alpha = 0.78f),
                textAlign = TextAlign.Center,
            )

            Spacer(Modifier.height(40.dp))

            TodaySummarySection(
                snapshot = snapshot,
                modifier = Modifier.padding(horizontal = 20.dp),
            )

            Spacer(Modifier.height(28.dp))

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                FilledTonalButton(
                    onClick = { showMemoSheet = true },
                    modifier = Modifier
                        .weight(1f)
                        .height(52.dp),
                    shape = RoundedCornerShape(26.dp),
                ) {
                    Icon(Icons.Rounded.EditNote, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("메모")
                }
                FilledTonalButton(
                    onClick = onOpenSchedule,
                    modifier = Modifier
                        .weight(1f)
                        .height(52.dp),
                    shape = RoundedCornerShape(26.dp),
                ) {
                    Icon(Icons.Rounded.EventAvailable, contentDescription = null)
                    Spacer(Modifier.width(8.dp))
                    Text("일정")
                }
            }

            Spacer(Modifier.height(40.dp))

            Text(
                text = "최근 대화",
                modifier = Modifier.padding(horizontal = 24.dp),
                style = MaterialTheme.typography.labelLarge,
                color = Color.White.copy(alpha = 0.45f),
                letterSpacing = 0.8.sp,
            )

            Spacer(Modifier.height(14.dp))

            if (receipts.isEmpty()) {
                Text(
                    text = "지금은 나눈 이야기가 없어서 조용히 비어 있어요.",
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 28.dp),
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.38f),
                    textAlign = TextAlign.Center,
                )
            } else {
                Column(
                    modifier = Modifier.padding(horizontal = 20.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    receipts.take(6).forEach { card ->
                        ConversationRow(
                            title = card.title,
                            subtitle = card.subtitle.orEmpty(),
                        )
                    }
                }
            }

            Spacer(Modifier.height(48.dp))
        }
    }
}

@Composable
private fun TodaySummarySection(
    snapshot: TodayHomeSnapshot?,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        color = Color.White.copy(alpha = 0.06f),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 22.dp, vertical = 22.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            Text(
                text = "오늘",
                style = MaterialTheme.typography.labelLarge,
                color = Color.White.copy(alpha = 0.42f),
            )
            if (snapshot == null) {
                Text(
                    text = "불러오는 중이에요...",
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.5f),
                )
            } else {
                SummaryLine(label = "일정", value = snapshot.scheduleLine)
                SummaryLine(label = "알림", value = snapshot.remindersLine)
                SummaryLine(label = "메모 · 할 일", value = snapshot.notesLine)
            }
        }
    }
}

@Composable
private fun SummaryLine(label: String, value: String) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = Color.White.copy(alpha = 0.38f),
        )
        Text(
            text = value,
            style = MaterialTheme.typography.bodyMedium,
            color = Color.White.copy(alpha = 0.82f),
        )
    }
}

@Composable
private fun ConversationRow(
    title: String,
    subtitle: String,
) {
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = Color.White.copy(alpha = 0.05f),
    ) {
        Column(Modifier.padding(horizontal = 18.dp, vertical = 16.dp)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium,
                color = Color.White.copy(alpha = 0.55f),
            )
            if (subtitle.isNotBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodyLarge,
                    color = Color.White.copy(alpha = 0.88f),
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
        }
    }
}

@Composable
private fun MemoQuickSheet(
    onSend: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var text by remember { mutableStateOf("") }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp)
            .padding(bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(
            text = "지금 적어둘까요?",
            style = MaterialTheme.typography.titleMedium,
        )
        Text(
            text = "ARIA에게 전달할 메모를 적어주세요. 짧은 문장이어도 충분해요.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        OutlinedTextField(
            value = text,
            onValueChange = { text = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("메모") },
            singleLine = false,
            minLines = 2,
        )
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End,
        ) {
            FilledTonalButton(
                onClick = onDismiss,
                shape = RoundedCornerShape(22.dp),
            ) {
                Text("닫기")
            }
            Spacer(Modifier.padding(8.dp))
            FilledTonalButton(
                onClick = {
                    val trimmed = text.trim()
                    if (trimmed.isNotBlank()) onSend("메모로 남겨줘: $trimmed")
                },
                shape = RoundedCornerShape(22.dp),
            ) {
                Text("보내기")
            }
        }
    }
}
