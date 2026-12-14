package mcd.android

import android.content.Intent
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

/** Starts the app on a JVM (Robolectric) and opens the main screens, so a crash at start shows up in CI. */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [35])
class StartTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun homeOpens() {
        rule.waitForIdle()
        check(rule.onAllNodesWithText("Mirror Clone Desktop").fetchSemanticsNodes().isNotEmpty())
    }

    @Test fun desktopOpensOffline() {
        val app = ApplicationProvider.getApplicationContext<McdApp>()
        val h = SavedHost(app.store.newId(), "test host", "debian", "192.0.2.1:7420", "AA:BB", "token")
        app.store.addHost(h)
        rule.activityRule.scenario.onActivity { it.onNewIntentForTest(Intent().putExtra("host", h.id)) }
        rule.waitForIdle()
        check(rule.onAllNodesWithText("Activities").fetchSemanticsNodes().isNotEmpty())
        app.store.removeHost(h.id)
    }
}
