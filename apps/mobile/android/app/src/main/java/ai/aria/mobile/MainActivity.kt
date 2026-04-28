package ai.aria.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import ai.aria.mobile.di.AppContainer
import ai.aria.mobile.ui.AriaApp
import ai.aria.mobile.ui.theme.AriaTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        AppContainer.initialize(applicationContext)
        enableEdgeToEdge()
        setContent {
            AriaTheme(darkTheme = true) {
                AriaApp()
            }
        }
    }
}

