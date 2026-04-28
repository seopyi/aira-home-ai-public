package ai.aria.mobile.ui.screens

import android.app.Activity
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import ai.aria.mobile.BuildConfig
import ai.aria.mobile.di.AppContainer
import kotlinx.coroutines.launch

@Composable
fun SettingsScreen(
    contentPadding: PaddingValues,
) {
    val context = LocalContext.current
    val activity = context as? Activity
    val scope = rememberCoroutineScope()

    var serverUrl by rememberSaveable { mutableStateOf(AppContainer.currentServerUrl()) }
    var statusMessage by rememberSaveable {
        mutableStateOf("현재 저장된 서버 주소: ${AppContainer.currentServerUrl()}")
    }

    Column(
        modifier = Modifier
            .padding(contentPadding)
            .padding(16.dp),
    ) {
        Text("서버 설정", style = MaterialTheme.typography.titleLarge)
        Text(
            text = "모바일 앱이 연결할 FastAPI 주소를 직접 바꿀 수 있어요. 저장하면 앱이 새 주소로 다시 연결됩니다.",
            modifier = Modifier.padding(top = 8.dp),
        )

        OutlinedTextField(
            value = serverUrl,
            onValueChange = { serverUrl = it },
            label = { Text("FastAPI URL") },
            modifier = Modifier
                .padding(top = 16.dp)
                .fillMaxWidth(),
            singleLine = true,
        )

        Button(
            onClick = {
                scope.launch {
                    statusMessage = runCatching {
                        val health = AppContainer.previewRepository(serverUrl).health()
                        "연결 성공: ${health.service} / ok=${health.ok}"
                    }.getOrElse { error ->
                        "연결 실패: ${error.message ?: "unknown error"}"
                    }
                }
            },
            modifier = Modifier.padding(top = 12.dp),
        ) {
            Text("연결 테스트")
        }

        Button(
            onClick = {
                statusMessage = runCatching {
                    val savedUrl = AppContainer.updateServerUrl(serverUrl)
                    activity?.recreate()
                    "저장 완료: $savedUrl"
                }.getOrElse { error ->
                    "저장 실패: ${error.message ?: "invalid url"}"
                }
            },
            modifier = Modifier.padding(top = 12.dp),
        ) {
            Text("저장하고 새로고침")
        }

        TextButton(
            onClick = {
                serverUrl = AppContainer.resetServerUrl()
                statusMessage = "기본값으로 복원: ${BuildConfig.ARIA_SERVER_URL}"
                activity?.recreate()
            },
            modifier = Modifier.padding(top = 4.dp),
        ) {
            Text("기본값 복원")
        }

        Text(
            text = statusMessage,
            modifier = Modifier.padding(top = 12.dp),
        )

        Text(
            text = "에뮬레이터는 보통 http://10.0.2.2:8000/, 실제 기기는 같은 Wi-Fi의 서버 IP 예: http://192.168.0.10:8000/ 를 사용하면 됩니다.",
            modifier = Modifier.padding(top = 16.dp),
        )
    }
}
