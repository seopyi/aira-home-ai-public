package ai.aria.mobile.ui

import androidx.activity.ComponentActivity
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Chat
import androidx.compose.material.icons.rounded.CalendarToday
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Insights
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import ai.aria.mobile.ui.screens.ConversationsScreen
import ai.aria.mobile.ui.screens.DayScreen
import ai.aria.mobile.ui.screens.HomeScreen
import ai.aria.mobile.ui.screens.InsightScreen
import ai.aria.mobile.ui.screens.SettingsScreen
import ai.aria.mobile.ui.viewmodel.AriaViewModel

@Composable
fun AriaApp() {
    val activity = LocalContext.current as ComponentActivity
    val ariaVm: AriaViewModel = viewModel(viewModelStoreOwner = activity)
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = backStackEntry?.destination?.route

    val items = listOf(
        BottomNavItem(route = "home", label = "홈", icon = Icons.Rounded.Home),
        BottomNavItem(route = "conversations", label = "대화", icon = Icons.AutoMirrored.Rounded.Chat),
        BottomNavItem(route = "today", label = "오늘", icon = Icons.Rounded.CalendarToday),
        BottomNavItem(route = "insight", label = "인사이트", icon = Icons.Rounded.Insights),
        BottomNavItem(route = "settings", label = "설정", icon = Icons.Rounded.Settings),
    )

    Scaffold(
        bottomBar = {
            NavigationBar(
                containerColor = MaterialTheme.colorScheme.surface,
                tonalElevation = 3.dp,
            ) {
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
                        icon = { Icon(imageVector = item.icon, contentDescription = item.label) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = MaterialTheme.colorScheme.primary,
                            selectedTextColor = MaterialTheme.colorScheme.primary,
                            indicatorColor = MaterialTheme.colorScheme.primary.copy(alpha = 0.14f),
                            unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant,
                        ),
                    )
                }
            }
        },
        containerColor = MaterialTheme.colorScheme.background,
    ) { innerPadding ->
        NavHost(
            navController = navController,
            startDestination = "home",
            modifier = Modifier,
        ) {
            composable("home") {
                HomeScreen(
                    contentPadding = innerPadding,
                    vm = ariaVm,
                    onOpenSchedule = {
                        navController.navigate("today") {
                            popUpTo(navController.graph.findStartDestination().id) {
                                saveState = true
                            }
                            launchSingleTop = true
                            restoreState = true
                        }
                    },
                )
            }
            composable("conversations") {
                ConversationsScreen(
                    contentPadding = innerPadding,
                    vm = ariaVm,
                )
            }
            composable("today") { DayScreen(contentPadding = innerPadding) }
            composable("insight") { InsightScreen(contentPadding = innerPadding) }
            composable("settings") { SettingsScreen(contentPadding = innerPadding) }
        }
    }
}

private data class BottomNavItem(
    val route: String,
    val label: String,
    val icon: ImageVector,
)
