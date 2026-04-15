package ai.aria.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import ai.aria.mobile.di.AppContainer

@Composable
fun SettingsScreen(
    contentPadding: PaddingValues,
) {
    var serverUrl by remember { mutableStateOf("http://10.0.2.2:8000/") }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .padding(16.dp),
    ) {
        Text("설정", style = MaterialTheme.typography.titleLarge)
        Text(
            text = "현재는 앱 내부에 서버 주소가 고정돼 있어요. 다음 단계에서 저장/주입으로 바꿔둘게요.",
            modifier = Modifier.padding(top = 8.dp),
        )

        OutlinedTextField(
            value = serverUrl,
            onValueChange = { serverUrl = it },
            label = { Text("서버 URL") },
            modifier = Modifier
                .padding(top = 16.dp)
                .fillMaxWidth(),
            singleLine = true,
        )

        Button(
            onClick = { /* placeholder */ },
            modifier = Modifier.padding(top = 12.dp),
        ) {
            Text("적용(준비중)")
        }

        Text(
            text = "디버그 팁: 에뮬레이터에서 로컬 서버는 보통 10.0.2.2:8000 으로 접근해요.",
            modifier = Modifier.padding(top = 16.dp),
        )
    }
}

