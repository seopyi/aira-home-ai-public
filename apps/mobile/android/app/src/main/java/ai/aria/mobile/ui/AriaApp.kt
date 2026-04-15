package ai.aria.mobile.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.Modifier
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.SpeakerNotes
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CalendarMonth
import androidx.compose.material.icons.rounded.Insights
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import ai.aria.mobile.ui.screens.AriaScreen
import ai.aria.mobile.ui.screens.BriefScreen
import ai.aria.mobile.ui.screens.DayScreen
import ai.aria.mobile.ui.screens.InsightScreen

@Composable
fun AriaApp() {
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = backStackEntry?.destination?.route

    val items = listOf(
        BottomNavItem(route = "aria", label = "ARIA", icon = Icons.Rounded.AutoAwesome),
        BottomNavItem(route = "day", label = "하루", icon = Icons.Rounded.CalendarMonth),
        BottomNavItem(route = "brief", label = "브리핑", icon = Icons.AutoMirrored.Rounded.SpeakerNotes),
        BottomNavItem(route = "insight", label = "인사이트", icon = Icons.Rounded.Insights),
    )

    Scaffold(
        bottomBar = {
            NavigationBar {
                items.forEach { item ->
                    val selected = currentRoute == item.route
                    NavigationBarItem(
                        selected = selected,
                        onClick = {
                            navController.navigate(item.route) {
                                popUpTo(navController.graph.findStartDestination().id) {
                                    saveState = true
                                }
                                launchSingleTop = true
                                restoreState = true
                            }
                        },
                        label = { Text(item.label) },
                        icon = { androidx.compose.material3.Icon(imageVector = item.icon, contentDescription = item.label) },
                    )
                }
            }
        },
        containerColor = MaterialTheme.colorScheme.background,
    ) { innerPadding ->
        NavHost(
            navController = navController,
            startDestination = "aria",
            modifier = Modifier,
        ) {
            composable("aria") { AriaScreen(contentPadding = innerPadding) }
            composable("day") { DayScreen(contentPadding = innerPadding) }
            composable("brief") { BriefScreen(contentPadding = innerPadding) }
            composable("insight") { InsightScreen(contentPadding = innerPadding) }
        }
    }
}

private data class BottomNavItem(
    val route: String,
    val label: String,
    val icon: ImageVector,
)

