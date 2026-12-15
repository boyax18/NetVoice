package com.netvoice.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.widget.Toast
import android.graphics.drawable.GradientDrawable
import android.media.AudioManager
import android.media.MediaRecorder
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.text.InputFilter
import android.text.InputType
import android.text.method.DigitsKeyListener
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import com.netvoice.app.audio.AudioCapture
import com.netvoice.app.protocol.Validation
import com.netvoice.app.ui.Palette
import com.netvoice.app.ui.actionButton
import com.netvoice.app.ui.card
import com.netvoice.app.ui.dp
import com.netvoice.app.ui.horizontal
import com.netvoice.app.ui.label
import com.netvoice.app.ui.margins
import com.netvoice.app.ui.pressable
import com.netvoice.app.ui.rounded
import com.netvoice.app.ui.vertical
import com.netvoice.app.ui.UpdateActions
import com.netvoice.app.ui.UpdatePanel
import com.netvoice.app.ui.updateSummary
import com.netvoice.app.update.InstallGate
import com.netvoice.app.update.InstallOutcome
import com.netvoice.app.update.UpdateConfig
import com.netvoice.app.update.UpdateInstaller
import com.netvoice.app.update.UpdateManager
import com.netvoice.app.update.UpdateNotifier
import com.netvoice.app.update.UpdatePhase
import com.netvoice.app.update.UpdateUiState
import com.netvoice.app.update.installGate

/**
 * Single activity with four screens: connection (UI-01), communication selection (UI-03),
 * push-to-talk (UI-02) and Settings with Application Updates. All networking/audio state lives in
 * [NetVoiceClient]; application updates live in the independent [UpdateManager].
 */
class MainActivity : Activity() {
    private enum class Screen { CONNECT, LOBBY, TALK, SETTINGS }

    private lateinit var client: NetVoiceClient
    private lateinit var updates: UpdateManager
    private val updateListener = UpdateManager.Listener { renderUpdates(it) }
    private lateinit var settingsView: View
    private lateinit var updatePanel: UpdatePanel
    private lateinit var connectUpdates: TextView
    private lateinit var lobbyUpdateBanner: TextView
    private lateinit var settingsInvite: InviteBanner
    private var installDialog: AlertDialog? = null
    private lateinit var connectListening: Switch
    private lateinit var lobbyListening: Switch
    private var resumed = false
    private lateinit var container: FrameLayout
    private var screen = Screen.CONNECT
    private var lastSessionId: Long? = null
    private var lastPtt = Ptt.IDLE
    private var pendingConnect: Pair<String, String>? = null
    private var backCallback: Any? = null
    private var keepScreenOn = false
    private var lastInviteId: Long? = null

    // One listener object per activity instance so an older instance stopping late cannot detach a newer one.
    private val stateListener = NetVoiceClient.Listener { render(it) }

    // Connection screen
    private lateinit var connectView: View
    private lateinit var usernameInput: EditText
    private lateinit var hostInput: EditText
    private lateinit var connectButton: Button
    private lateinit var cancelReconnect: Button
    private lateinit var wifiText: TextView
    private lateinit var connectStatus: TextView
    private lateinit var connectError: TextView

    // Selection screen
    private lateinit var lobbyView: View
    private lateinit var lobbyStatus: TextView
    private lateinit var lobbyIdentity: TextView
    private lateinit var lobbyNotice: TextView
    private lateinit var currentCard: LinearLayout
    private lateinit var currentText: TextView
    private lateinit var groupList: LinearLayout
    private lateinit var userList: LinearLayout
    private lateinit var lobbyInvite: InviteBanner

    // Talk screen
    private lateinit var talkView: View
    private lateinit var talkTitle: TextView
    private lateinit var talkSubtitle: TextView
    private lateinit var talkMembers: TextView
    private lateinit var talkStatus: TextView
    private lateinit var speakerText: TextView
    private lateinit var pttButton: TextView
    private lateinit var voiceText: TextView
    private lateinit var talkNotice: TextView
    private lateinit var leaveButton: Button
    private lateinit var talkInvite: InviteBanner

    private val prefs by lazy { getSharedPreferences("netvoice", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        client = NetVoiceClient.get(this)
        updates = UpdateManager.get(this)
        applyAudioSource(intent)
        volumeControlStream = AudioManager.STREAM_MUSIC
        window.decorView.setBackgroundColor(Palette.BG)
        container = FrameLayout(this).apply { setBackgroundColor(Palette.BG) }
        container.setOnApplyWindowInsetsListener { v, insets -> applyInsets(v, insets) }
        connectView = buildConnect()
        lobbyView = buildLobby()
        talkView = buildTalk()
        settingsView = buildSettings()
        for (view in listOf(connectView, lobbyView, talkView, settingsView)) container.addView(view)
        setContentView(container)
        showScreen(Screen.CONNECT)
        updates.onAppStarted()
        // Asked once, at the first start, because update notifications are on by default; never repeated.
        if (!handleUpdateIntent(intent) && updates.shouldAskNotificationPermission()) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_UPDATE_NOTIFICATIONS)
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        applyAudioSource(intent)
        handleUpdateIntent(intent)
    }

    /**
     * A tap on the update notification opens Application Updates. "Update Now" also starts the download; once it is
     * verified, installation goes through the voice-session gate and Android's own confirmation screen.
     */
    private fun handleUpdateIntent(intent: android.content.Intent?): Boolean {
        if (intent?.action != UpdateNotifier.ACTION_OPEN_UPDATES) return false
        // Notification action buttons do not auto-cancel; the user has answered it.
        UpdateNotifier.cancel(this)
        openSettings()
        if (intent.getBooleanExtra(UpdateNotifier.EXTRA_START_DOWNLOAD, false)) updates.startUpdate(installAfter = true)
        intent.action = null
        return true
    }

    /**
     * Diagnostic microphone-source switch (not shown in the UI), persisted across launches:
     * `adb shell am start -n com.netvoice.app/.MainActivity --es nv_audio_source mic|voice`
     */
    private fun applyAudioSource(intent: android.content.Intent?) {
        val requested = intent?.getStringExtra("nv_audio_source")
        if (requested == "mic" || requested == "voice") prefs.edit().putString("audio_source", requested).apply()
        AudioCapture.preferredSource = when (prefs.getString("audio_source", DEFAULT_AUDIO_SOURCE)) {
            "voice" -> MediaRecorder.AudioSource.VOICE_COMMUNICATION
            else -> MediaRecorder.AudioSource.MIC
        }
    }

    override fun onStart() {
        super.onStart()
        client.activityStarted(stateListener)
        updates.addListener(updateListener)
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (hasWindowFocus()) client.activityResumed(stateListener)
        // Returning from "Install unknown apps": continue a waiting installation once permission is granted.
        if (updates.onResumed()) requestInstall()
        renderUpdates(updates.current)
    }

    override fun onPause() {
        resumed = false
        client.activityPaused(stateListener)
        super.onPause()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (resumed && hasFocus) client.activityResumed(stateListener)
        else client.activityPaused(stateListener)
    }

    override fun onStop() {
        updates.removeListener(updateListener)
        client.activityStopped(stateListener, isChangingConfigurations)
        super.onStop()
    }

    // ------------------------------------------------------------------ insets & back
    @Suppress("DEPRECATION")
    private fun applyInsets(view: View, insets: WindowInsets): WindowInsets {
        if (Build.VERSION.SDK_INT >= 30) {
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime() or WindowInsets.Type.displayCutout())
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
        } else {
            view.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
        }
        return insets
    }

    private fun handleBack(): Boolean = when (screen) {
        Screen.TALK -> { showScreen(Screen.LOBBY); true }
        Screen.LOBBY -> { moveTaskToBack(true); true }
        Screen.SETTINGS -> { closeSettings(); true }
        Screen.CONNECT -> false
    }

    private fun openSettings() {
        if (screen != Screen.SETTINGS) showScreen(Screen.SETTINGS)
    }

    /** Settings is reachable from any screen; leaving it returns to whatever the connection state calls for. */
    private fun closeSettings() {
        val state = client.latest
        showScreen(
            when {
                state.link != Link.CONNECTED -> Screen.CONNECT
                state.session != null -> Screen.TALK
                else -> Screen.LOBBY
            },
        )
    }

    private fun updateBackHandling() {
        if (Build.VERSION.SDK_INT < 33) return
        val wantCallback = screen != Screen.CONNECT
        val dispatcher = onBackInvokedDispatcher
        if (wantCallback && backCallback == null) {
            val callback = OnBackInvokedCallback { handleBack() }
            dispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback)
            backCallback = callback
        } else if (!wantCallback && backCallback != null) {
            dispatcher.unregisterOnBackInvokedCallback(backCallback as OnBackInvokedCallback)
            backCallback = null
        }
    }

    // API 33+ (including predictive back) is handled by the OnBackInvokedCallback in updateBackHandling();
    // this override only serves Android 8–12, where onBackPressed is still the back mechanism.
    @Deprecated("Used only below API 33")
    @Suppress("DEPRECATION", "GestureBackNavigation")
    override fun onBackPressed() {
        if (!handleBack()) super.onBackPressed()
    }

    // ------------------------------------------------------------------ screens
    private fun scrollScreen(content: View): ScrollView = ScrollView(this).apply {
        isFillViewport = true
        addView(content)
        layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
    }

    private fun input(hint: String, description: String): EditText = EditText(this).apply {
        this.hint = hint
        contentDescription = description
        setTextColor(Palette.TEXT)
        setHintTextColor(Palette.MUTED)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
        background = rounded(Palette.SURFACE_ALT, 10, Palette.BORDER)
        setPadding(dp(14), dp(12), dp(14), dp(12))
        isSingleLine = true
        minHeight = dp(52)
    }

    private fun buildConnect(): View {
        val root = vertical().apply { setPadding(dp(24), dp(32), dp(24), dp(24)) }
        root.addView(label("NetVoice", 34f, Palette.TEXT, bold = true))
        root.addView(label("Offline Wi-Fi Walkie-Talkie", 16f, Palette.MUTED).margins(bottom = 24))

        val form = card()
        form.addView(label("Username", 14f, Palette.MUTED))
        usernameInput = input("e.g. Ana", "Username").apply {
            filters = arrayOf(InputFilter.LengthFilter(Validation.USERNAME_MAX))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
            imeOptions = EditorInfo.IME_ACTION_NEXT
            setText(prefs.getString("username", ""))
        }
        form.addView(usernameInput.margins(top = 6, bottom = 16))
        form.addView(label("Server IP address", 14f, Palette.MUTED))
        hostInput = input("IPv4 address from the server", "Server IP address").apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
            keyListener = DigitsKeyListener.getInstance("0123456789.")
            filters = arrayOf(InputFilter.LengthFilter(15))
            imeOptions = EditorInfo.IME_ACTION_GO
            setSelectAllOnFocus(true)
            setText(prefs.getString("host", ""))
            setOnEditorActionListener { _, action, _ ->
                if (action == EditorInfo.IME_ACTION_GO) { onConnectPressed(); true } else false
            }
        }
        form.addView(hostInput.margins(top = 6, bottom = 20))
        connectButton = actionButton("Connect", Palette.GREEN) { onConnectPressed() }
        form.addView(connectButton)
        cancelReconnect = actionButton("Cancel reconnect", Palette.RED, filled = false) { client.disconnect() }
        form.addView(cancelReconnect.margins(top = 8))
        connectListening = listeningSwitch()
        form.addView(connectListening.margins(top = 12))
        root.addView(form)

        connectStatus = label("", 15f, Palette.AMBER).apply {
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        root.addView(connectStatus.margins(top = 16))
        connectError = label("", 15f, Palette.RED).apply { visibility = View.GONE }
        root.addView(connectError.margins(top = 16))
        wifiText = label("", 14f, Palette.MUTED)
        root.addView(wifiText.margins(top = 16))
        root.addView(
            label(
                "Works without internet or mobile data. The phone and the NetVoice server must be on the same " +
                    "local network (or routed local networks). The connection to the server is encrypted and the " +
                    "server's identity is checked. The server itself can hear all voice: this is not end-to-end encryption.",
                13f, Palette.MUTED,
            ).margins(top = 12),
        )
        connectUpdates = updateEntry("Settings and application updates")
        root.addView(connectUpdates.margins(top = 20))
        return scrollScreen(root)
    }

    /** A tappable row that opens Settings › Application Updates and shows the current update status. */
    private fun updateEntry(description: String): TextView = label("", 15f, Palette.TEXT).apply {
        background = pressable(rounded(Palette.SURFACE, 12, Palette.BORDER))
        setPadding(dp(16), dp(12), dp(16), dp(12))
        minHeight = dp(52)
        isClickable = true
        contentDescription = description
        setOnClickListener { openSettings() }
    }

    private fun buildSettings(): View {
        val root = vertical().apply { setPadding(dp(20), dp(12), dp(20), dp(24)) }
        root.addView(actionButton("◀ Back", Palette.BLUE, filled = false) { closeSettings() }.apply {
            contentDescription = "Close settings"
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        root.addView(label("Settings", 26f, Palette.TEXT, bold = true).margins(top = 12))
        // Invitations stay answerable while Settings is open.
        settingsInvite = InviteBanner()
        root.addView(settingsInvite.root.margins(top = 8))
        root.addView(label("Application Updates", 18f, Palette.TEXT, bold = true).margins(top = 16, bottom = 8))
        updatePanel = UpdatePanel(this, object : UpdateActions {
            override fun check() = updates.checkNow()
            override fun updateNow() = updates.startUpdate(installAfter = true)
            override fun remindLater() = updates.remindLater()
            override fun cancelDownload() = updates.cancelDownload()
            override fun install() = requestInstall()
            override fun allowInstalls() = openInstallPermission()
            override fun allowNotifications() = requestUpdateNotifications()
            override fun setAutomatic(enabled: Boolean) = updates.setAutoCheck(enabled)
            override fun openWebsite() = openDownloadWebsite()
        })
        root.addView(updatePanel.root)
        return scrollScreen(root)
    }

    private fun buildLobby(): View {
        val root = vertical().apply { setPadding(dp(20), dp(16), dp(20), dp(20)) }
        val header = horizontal()
        val titles = vertical()
        titles.addView(label("NetVoice", 22f, Palette.TEXT, bold = true))
        lobbyIdentity = label("", 14f, Palette.MUTED)
        titles.addView(lobbyIdentity)
        header.addView(titles, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(actionButton("⚙", Palette.BLUE, filled = false) { openSettings() }.apply {
            contentDescription = "Settings and application updates"
            minWidth = dp(52)
            minimumWidth = dp(52)
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            rightMargin = dp(8)
        })
        header.addView(actionButton("Disconnect", Palette.RED, filled = false) { client.disconnect() }.apply {
            minWidth = dp(120)
        })
        root.addView(header)
        lobbyStatus = label("", 14f, Palette.GREEN, bold = true)
        root.addView(lobbyStatus.margins(top = 8))
        lobbyListening = listeningSwitch()
        root.addView(lobbyListening.margins(top = 8))
        lobbyUpdateBanner = updateEntry("Update available. Open application updates.").apply {
            background = pressable(rounded(Palette.SURFACE_ALT, 12, Palette.AMBER))
            visibility = View.GONE
        }
        root.addView(lobbyUpdateBanner.margins(top = 8))
        lobbyNotice = noticeView()
        root.addView(lobbyNotice.margins(top = 8))
        lobbyInvite = InviteBanner()
        root.addView(lobbyInvite.root.margins(top = 8))

        currentCard = card().apply {
            background = pressable(rounded(Palette.SURFACE_ALT, 14, Palette.BLUE))
            isClickable = true
            setOnClickListener { showScreen(Screen.TALK) }
        }
        currentText = label("", 16f, Palette.TEXT, bold = true)
        currentCard.addView(currentText)
        currentCard.addView(label("Tap to open push-to-talk", 13f, Palette.MUTED))
        root.addView(currentCard.margins(top = 12))

        root.addView(label("Group channels", 18f, Palette.TEXT, bold = true).margins(top = 20))
        root.addView(label("Tap a group to join. Everyone in the group hears the speaker.", 13f, Palette.MUTED))
        groupList = vertical()
        root.addView(groupList.margins(top = 8))

        root.addView(label("People", 18f, Palette.TEXT, bold = true).margins(top = 20))
        root.addView(label("Call someone who is idle, or invite someone in a channel or private call.",
            13f, Palette.MUTED))
        userList = vertical()
        root.addView(userList.margins(top = 8))
        return scrollScreen(root)
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun buildTalk(): View {
        val root = vertical().apply { setPadding(dp(20), dp(12), dp(20), dp(20)) }
        val header = horizontal()
        header.addView(actionButton("◀ Channels", Palette.BLUE, filled = false) { showScreen(Screen.LOBBY) }.apply {
            contentDescription = "Back to channels and people"
        })
        talkStatus = label("", 13f, Palette.GREEN, bold = true).apply { gravity = Gravity.END }
        header.addView(talkStatus, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        root.addView(header)
        talkInvite = InviteBanner()
        root.addView(talkInvite.root.margins(top = 8))

        talkTitle = label("", 26f, Palette.TEXT, bold = true)
        root.addView(talkTitle.margins(top = 12))
        talkSubtitle = label("", 14f, Palette.MUTED)
        root.addView(talkSubtitle)
        talkMembers = label("", 14f, Palette.MUTED)
        root.addView(talkMembers.margins(top = 4))

        speakerText = label("", 20f, Palette.TEXT, bold = true).apply {
            gravity = Gravity.CENTER
            background = rounded(Palette.SURFACE, 14, Palette.BORDER)
            setPadding(dp(12), dp(16), dp(12), dp(16))
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        root.addView(speakerText.margins(top = 16))

        val size = minOf(dp(240), (resources.displayMetrics.widthPixels * 0.62).toInt())
        pttButton = label("HOLD\nTO TALK", 22f, Palette.TEXT, bold = true).apply {
            gravity = Gravity.CENTER
            isClickable = true
            isFocusable = true
            contentDescription = "Push to talk. Press and hold to speak, release to listen."
            setOnTouchListener { v, event -> onPttTouch(v, event) }
        }
        root.addView(pttButton, LinearLayout.LayoutParams(size, size).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            topMargin = dp(24)
            bottomMargin = dp(16)
        })

        voiceText = label("", 13f, Palette.MUTED).apply { gravity = Gravity.CENTER }
        root.addView(voiceText)
        talkNotice = noticeView()
        root.addView(talkNotice.margins(top = 8))
        val spacer = View(this)
        root.addView(spacer, LinearLayout.LayoutParams(1, 0, 1f))
        leaveButton = actionButton("Leave channel", Palette.RED, filled = false) { client.leave() }
        root.addView(leaveButton.margins(top = 16))
        return scrollScreen(root)
    }

    private fun noticeView(): TextView = label("", 14f, Palette.TEXT).apply {
        background = rounded(Palette.SURFACE_ALT, 10, Palette.AMBER)
        setPadding(dp(12), dp(10), dp(12), dp(10))
        visibility = View.GONE
        accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        setOnClickListener { client.clearNotice() }
    }

    private fun showScreen(target: Screen) {
        val entering = screen != target
        screen = target
        connectView.visibility = if (target == Screen.CONNECT) View.VISIBLE else View.GONE
        lobbyView.visibility = if (target == Screen.LOBBY) View.VISIBLE else View.GONE
        talkView.visibility = if (target == Screen.TALK) View.VISIBLE else View.GONE
        settingsView.visibility = if (target == Screen.SETTINGS) View.VISIBLE else View.GONE
        updateBackHandling()
        // The connection screen triggers a (throttled, internet-only) update check; it never waits for the server.
        if (entering && target == Screen.CONNECT && ::updates.isInitialized) updates.onConnectionScreen()
        render(client.latest)
    }

    // ------------------------------------------------------------------ actions
    private fun listeningSwitch(): Switch = Switch(this).apply {
        text = "Background Listening"
        setTextColor(Palette.TEXT)
        textSize = 16f
        minHeight = dp(48)
        isChecked = client.latest.backgroundListening
        setOnClickListener {
            client.setBackgroundListening(isChecked)
            if (isChecked && Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
            }
        }
    }

    private fun onConnectPressed() {
        val name = Validation.username(usernameInput.text.toString())
        val host = Validation.ipv4(hostInput.text.toString())
        when {
            name == null -> showConnectError("Enter a username: 1–24 letters, digits, spaces, '.', '_' or '-'.")
            host == null -> showConnectError("Enter the current IPv4 address shown by the NetVoice server.")
            else -> {
                prefs.edit().putString("username", name).putString("host", host).apply()
                val missing = listOf(Manifest.permission.RECORD_AUDIO, LOCAL_NETWORK)
                    .filter { it != LOCAL_NETWORK || Build.VERSION.SDK_INT >= 37 }
                    .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
                if (missing.isEmpty()) {
                    client.connect(host, name)
                } else {
                    pendingConnect = host to name
                    requestPermissions(missing.toTypedArray(), REQUEST_CONNECT)
                }
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val denied = permissions.filterIndexed { i, _ -> grantResults.getOrNull(i) != PackageManager.PERMISSION_GRANTED }
        when (requestCode) {
            REQUEST_CONNECT -> {
                val target = pendingConnect ?: return
                pendingConnect = null
                if (LOCAL_NETWORK in denied) {
                    showConnectError("NetVoice needs the local network permission to reach the server on this Wi-Fi. " +
                        "Allow it and press Connect again.")
                    return
                }
                client.connect(target.first, target.second)
                if (Manifest.permission.RECORD_AUDIO in denied) {
                    client.notice("Microphone permission denied: you can listen but not talk.")
                }
            }
            REQUEST_MIC -> if (Manifest.permission.RECORD_AUDIO in denied) {
                client.notice(
                    if (shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) {
                        "Microphone permission is required to talk."
                    } else {
                        "Microphone permission is blocked. Enable it in Settings › Apps › NetVoice › Permissions."
                    },
                )
            } else {
                client.notice("Microphone allowed. Press and hold to talk.")
            }
            REQUEST_NOTIFICATIONS -> {
                NetVoiceService.refreshNotifications()
                updates.refreshPermissionState()
                if (Manifest.permission.POST_NOTIFICATIONS in denied) {
                    client.notice("Allow NetVoice notifications to use listening and invitation controls outside the app.")
                }
            }
            // The same permission serves Background Listening, so refresh both.
            REQUEST_UPDATE_NOTIFICATIONS -> {
                NetVoiceService.refreshNotifications()
                updates.refreshPermissionState()
            }
        }
    }

    // ------------------------------------------------------------------ application updates
    /** Settings › Application Updates, the connection-screen entry and the lobby banner. Main thread. */
    private fun renderUpdates(state: UpdateUiState) {
        if (!::updatePanel.isInitialized) return
        updatePanel.render(state)
        val (summary, color) = updateSummary(state)
        connectUpdates.text = SpannableStringBuilder("⚙  Settings and application updates\n").apply {
            val start = length
            append(summary)
            setSpan(ForegroundColorSpan(color), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
        val worthShowing = state.updateAvailable && state.phase != UpdatePhase.UNSUPPORTED &&
            !(state.phase == UpdatePhase.AVAILABLE && state.snoozed)
        lobbyUpdateBanner.text = "⬆  $summary · Tap to open Application Updates"
        lobbyUpdateBanner.visibility = if (worthShowing) View.VISIBLE else View.GONE

        // Only the visible Settings screen continues "Update Now" into installation, and never mid-transmission.
        if (screen == Screen.SETTINGS && resumed && client.latest.ptt == Ptt.IDLE && updates.consumeAutoInstall()) {
            requestInstall()
        }
        // Android's confirmation screen can only be started by a visible activity.
        if (state.confirmationPending && resumed) launchInstallConfirmation()
    }

    /** Applies the voice-session gate before handing a verified update to Android's installer. */
    private fun requestInstall() {
        when (installGate(client.latest)) {
            InstallGate.WAIT_FOR_PTT ->
                Toast.makeText(this, "Release the talk button before installing the update.", Toast.LENGTH_LONG).show()
            InstallGate.ALLOWED -> updates.install()
            InstallGate.CONFIRM_DISCONNECT -> {
                if (installDialog?.isShowing == true) return
                val session = client.latest.session
                val ending = when {
                    session == null -> "your connection to the NetVoice server"
                    session.isDirect -> "your private call with ${session.name} and your server connection"
                    else -> "your connection to the ${session.name} channel"
                }
                installDialog = AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                    .setTitle("Install the update now?")
                    .setMessage(
                        "NetVoice closes while Android installs the update. This ends $ending, and Background " +
                            "Listening stops until you open NetVoice again. Saved settings are kept.",
                    )
                    .setPositiveButton("Install update") { _, _ -> updates.install() }
                    .setNegativeButton("Not now", null)
                    .show()
            }
        }
    }

    private fun launchInstallConfirmation() {
        val confirm = updates.takeConfirmation() ?: return
        try {
            startActivity(confirm)
        } catch (e: ActivityNotFoundException) {
            updates.onInstallFinished(InstallOutcome.Failed("Android's installer could not be opened."))
        }
    }

    /** Android's per-app "Install unknown apps" screen; onResume continues once it is allowed. */
    private fun openInstallPermission() {
        try {
            startActivity(UpdateInstaller.permissionIntent(this))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, "Open Settings › Apps › NetVoice › Install unknown apps.", Toast.LENGTH_LONG).show()
        }
    }

    /** Asks for notification permission while Android still allows it, otherwise opens NetVoice's notification settings. */
    private fun requestUpdateNotifications() {
        val canPrompt = Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
            (!updates.notificationPermissionAsked || shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS))
        if (canPrompt) {
            updates.noteNotificationPermissionRequested()
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_UPDATE_NOTIFICATIONS)
            return
        }
        try {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, "Open Settings › Apps › NetVoice › Notifications.", Toast.LENGTH_LONG).show()
        }
    }

    private fun openDownloadWebsite() {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(UpdateConfig.WEBSITE)))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, "Open ${UpdateConfig.WEBSITE} in a web browser.", Toast.LENGTH_LONG).show()
        }
    }

    private fun onPttTouch(view: View, event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_MIC)
                    return true
                }
                // Keep the enclosing ScrollView from stealing the gesture (which would cancel PTT mid-sentence).
                view.parent?.requestDisallowInterceptTouchEvent(true)
                view.isPressed = true
                client.pttDown()
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                view.isPressed = false
                client.pttUp()
                if (event.actionMasked == MotionEvent.ACTION_UP) view.performClick()
            }
        }
        return true
    }

    private fun showConnectError(text: String) {
        connectError.text = text
        connectError.visibility = View.VISIBLE
    }

    // ------------------------------------------------------------------ rendering
    private fun render(state: UiState) {
        val online = state.link == Link.CONNECTED
        connectListening.isChecked = state.backgroundListening
        lobbyListening.isChecked = state.backgroundListening
        val keepAwake = online && !state.backgroundListening
        // Window flag changes trigger a window relayout, so only touch the flag on transitions.
        if (keepAwake != keepScreenOn) {
            keepScreenOn = keepAwake
            if (keepAwake) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }

        // Navigation driven by session changes. Settings is left only by the user (Back), whatever the connection does;
        // closing it then opens the screen the current connection state calls for.
        val sessionId = state.session?.id
        if (screen == Screen.SETTINGS) {
            lastSessionId = sessionId
        } else {
            if (!online && screen != Screen.CONNECT) {
                showScreen(Screen.CONNECT)
                return
            }
            if (online && screen == Screen.CONNECT) {
                showScreen(if (sessionId != null) Screen.TALK else Screen.LOBBY)
                return
            }
            if (sessionId != lastSessionId) {
                lastSessionId = sessionId
                if (online) {
                    showScreen(if (sessionId != null) Screen.TALK else Screen.LOBBY)
                    return
                }
            }
        }

        renderConnect(state)
        if (online) {
            renderLobby(state)
            renderTalk(state)
            lobbyInvite.render(state)
            talkInvite.render(state)
            settingsInvite.render(state)
        } else {
            settingsInvite.root.visibility = View.GONE
        }
        val invite = state.invitation
        if (invite?.id != lastInviteId) {
            lastInviteId = invite?.id
            if (invite?.incoming == true) container.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        }
        if (state.ptt != lastPtt) {
            if (state.ptt == Ptt.TALKING) pttButton.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            lastPtt = state.ptt
        }
    }

    private fun renderConnect(state: UiState) {
        val connecting = state.link == Link.CONNECTING
        val reconnecting = state.link == Link.RECONNECTING
        connectButton.isEnabled = !connecting
        connectButton.text = when {
            connecting -> "Connecting…"
            reconnecting -> "Connect now"
            else -> "Connect"
        }
        val progress = when {
            state.secure == Secure.ESTABLISHING && (connecting || reconnecting) -> "Establishing secure connection…"
            connecting -> "Connecting…"
            reconnecting -> "Reconnecting…"
            else -> null
        }
        connectStatus.text = progress.orEmpty()
        connectStatus.visibility = if (progress == null) View.GONE else View.VISIBLE
        connectButton.alpha = if (connecting) 0.6f else 1f
        cancelReconnect.visibility = if (reconnecting) View.VISIBLE else View.GONE
        val message = state.error ?: state.notice
        if (message != null && !connecting) showConnectError(message) else connectError.visibility = View.GONE
        wifiText.text = state.wifiAddress?.let { "Wi-Fi · this phone is $it" }
            ?: "No Wi-Fi with an IPv4 address is available."
        wifiText.setTextColor(if (state.wifiAddress == null) Palette.AMBER else Palette.MUTED)
    }

    /** The secure indicator appears only in [Link.CONNECTED], which is reached only after every TLS check passed. */
    private fun statusLine(state: UiState): Pair<String, Int> = when (state.link) {
        Link.CONNECTED -> (if (state.secure == Secure.ESTABLISHED) "● Secure connection established" else "Connecting…") to
            if (state.secure == Secure.ESTABLISHED) Palette.GREEN else Palette.AMBER
        Link.RECONNECTING -> (state.error ?: "Reconnecting…") to Palette.AMBER
        Link.CONNECTING -> (if (state.secure == Secure.ESTABLISHING) "Establishing secure connection…" else "Connecting…") to
            Palette.AMBER
        Link.DISCONNECTED -> "Disconnected" to Palette.RED
    }

    private fun tlsLabel(state: UiState): String = state.secureProtocol?.replace("TLSv", "TLS ") ?: "TLS"

    private fun renderNotice(view: TextView, text: String?) {
        view.text = text.orEmpty()
        view.visibility = if (text.isNullOrEmpty()) View.GONE else View.VISIBLE
    }

    private fun voiceWarning(state: UiState): String? =
        if (state.voiceDelayed) "Control is connected. No voice reply on UDP port ${state.voicePort}." else null

    private fun renderLobby(state: UiState) {
        lobbyIdentity.text = "${state.username} · server ${state.host} · ${tlsLabel(state)}"
        val (status, color) = statusLine(state)
        lobbyStatus.text = status
        lobbyStatus.setTextColor(color)
        renderNotice(lobbyNotice, state.notice ?: voiceWarning(state))

        val session = state.session
        currentCard.visibility = if (session != null) View.VISIBLE else View.GONE
        if (session != null) {
            currentText.text = if (session.isDirect) "In private call: ${session.name}"
            else "In group: ${session.name} · ${session.members.size} member(s)"
        }

        groupList.removeAllViews()
        for (group in state.groups) {
            val speaker = group.speakerId?.let { id -> state.users.firstOrNull { it.id == id }?.name }
            val detail = buildString {
                append("${group.memberCount} member(s)")
                if (speaker != null) append(" · $speaker speaking")
            }
            val current = session?.id == group.id
            groupList.addView(
                row(group.name, detail, if (speaker != null) Palette.RED else if (current) Palette.BLUE else null, current) {
                    if (current) showScreen(Screen.TALK) else client.joinGroup(group.id)
                }.margins(bottom = 8),
            )
        }

        userList.removeAllViews()
        val others = state.users.filter { it.id != state.selfId }
        if (others.isEmpty()) {
            userList.addView(label("No other users are connected yet.", 14f, Palette.MUTED))
        }
        val invite = state.invitation
        for (user in others) {
            val group = state.groups.firstOrNull { it.id == user.sessionId }
            val inMyCall = session?.isDirect == true && session.members.any { it.id == user.id }
            val invited = invite != null && !invite.incoming && invite.peerId == user.id
            val inviting = invite != null && invite.incoming && invite.peerId == user.id
            val detail = when {
                user.speaking -> "Speaking"
                inMyCall -> "In a private call with you"
                invited -> "Invitation sent · waiting for an answer"
                inviting -> "Invites you to a private call"
                group != null -> "In ${group.name}"
                user.sessionId != null -> "In a private call"
                else -> "Idle · online"
            }
            val accent = when {
                user.speaking -> Palette.RED
                inMyCall -> Palette.BLUE
                invited || inviting -> Palette.AMBER
                else -> null
            }
            userList.addView(
                row(user.name, detail, accent, inMyCall) {
                    if (inMyCall) showScreen(Screen.TALK) else client.call(user.id)
                }.apply {
                    contentDescription = "${user.name}, $detail. " +
                        when {
                            inMyCall -> "Tap to open the call."
                            user.sessionId != null -> "Tap to invite to a private call."
                            else -> "Tap to call."
                        }
                }.margins(bottom = 8),
            )
        }
    }

    private fun row(title: String, detail: String, accent: Int?, selected: Boolean, onClick: () -> Unit): View {
        val row = horizontal().apply {
            background = pressable(rounded(if (selected) Palette.SURFACE_ALT else Palette.SURFACE, 12,
                if (selected) Palette.BLUE else Palette.BORDER))
            setPadding(dp(16), dp(12), dp(16), dp(12))
            minimumHeight = dp(60)
            isClickable = true
            setOnClickListener { onClick() }
        }
        val dot = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(accent ?: Palette.GREEN)
            }
        }
        row.addView(dot, LinearLayout.LayoutParams(dp(10), dp(10)).apply { rightMargin = dp(14) })
        val texts = vertical()
        texts.addView(label(title, 17f, Palette.TEXT, bold = true))
        texts.addView(label(detail, 14f, accent ?: Palette.MUTED))
        row.addView(texts, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(label("›", 24f, Palette.MUTED))
        return row
    }

    private fun renderTalk(state: UiState) {
        val (status, color) = statusLine(state)
        talkStatus.text = status
        talkStatus.setTextColor(color)
        val session = state.session
        if (session == null) {
            talkTitle.text = "No channel selected"
            talkSubtitle.text = "Go back and choose a group or a person."
            talkMembers.text = ""
            speakerText.text = "—"
            leaveButton.visibility = View.GONE
        } else {
            talkTitle.text = session.name
            talkSubtitle.text = if (session.isDirect) "Private call (one-to-one)"
            else "Group channel · ${session.members.size} member(s)"
            talkMembers.text = "Members: " + session.members.joinToString(", ") { if (it.id == state.selfId) "${it.name} (you)" else it.name }
            leaveButton.visibility = View.VISIBLE
            leaveButton.text = if (session.isDirect) "End private call" else "Leave channel"
        }
        val speakerId = session?.speakerId
        val selfSpeaking = state.ptt == Ptt.TALKING || (speakerId != null && speakerId == state.selfId)
        when {
            selfSpeaking -> { speakerText.text = "You are talking"; speakerText.setTextColor(Palette.RED) }
            speakerId != null -> { speakerText.text = "🔊 ${session.speakerName ?: "Someone"} is speaking"; speakerText.setTextColor(Palette.GREEN) }
            session != null -> { speakerText.text = "Channel clear"; speakerText.setTextColor(Palette.MUTED) }
        }

        val busy = speakerId != null && speakerId != state.selfId
        val (text, fill) = when {
            state.ptt == Ptt.TALKING -> "TALKING\nrelease to listen" to Palette.RED
            state.ptt == Ptt.REQUESTING -> "WAITING…" to Palette.AMBER
            state.link != Link.CONNECTED || session == null -> "OFFLINE" to Palette.SURFACE_ALT
            busy -> "BUSY\nlistening" to Palette.SURFACE_ALT
            else -> "HOLD\nTO TALK" to Palette.GREEN
        }
        pttButton.text = text
        pttButton.setTextColor(if (fill == Palette.SURFACE_ALT) Palette.MUTED else Palette.BG)
        pttButton.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(fill)
            setStroke(dp(4), if (state.ptt == Ptt.TALKING) Palette.TEXT else Palette.BORDER)
        }
        pttButton.contentDescription = "Push to talk, ${text.replace('\n', ' ').lowercase()}. Press and hold to speak."

        voiceText.text = buildString {
            append(if (state.voiceReady) "Encrypted voice link ready" else "Voice link connecting…")
            if (state.floorScope == "global") append(" · one speaker at a time on this server")
            append(" · max ${state.maxTalkMs / 1000} s per turn")
        }
        voiceText.setTextColor(if (state.voiceReady) Palette.MUTED else Palette.AMBER)
        renderNotice(talkNotice, state.notice ?: voiceWarning(state))
    }

    /** Pending private-call invitation: Accept/Decline for the invited user, Cancel for the caller. */
    private inner class InviteBanner {
        val root: LinearLayout = card().apply {
            background = rounded(Palette.SURFACE_ALT, 14, Palette.AMBER)
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        private val title = label("", 17f, Palette.TEXT, bold = true)
        private val detail = label("", 14f, Palette.MUTED)
        private val answers = horizontal()
        private var key: InvitationKey? = null
        private val cancel = actionButton("Cancel invitation", Palette.RED, filled = false) {
            respond(InvitationAction.CANCEL)
        }

        private fun respond(action: InvitationAction) {
            key?.let { client.answerInvite(action, it) }
        }

        init {
            root.addView(title)
            root.addView(detail.margins(top = 4))
            answers.addView(actionButton("Accept", Palette.GREEN) { respond(InvitationAction.ACCEPT) },
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = dp(8) })
            answers.addView(actionButton("Decline", Palette.RED, filled = false) { respond(InvitationAction.DECLINE) },
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            root.addView(answers.margins(top = 12))
            root.addView(cancel.margins(top = 12))
        }

        fun render(state: UiState) {
            val invite = state.invitation?.takeIf { SystemClock.elapsedRealtime() < it.deadlineMs }
            key = invite?.let { InvitationKey(state.connectionGeneration, it.id) }
            root.visibility = if (invite == null) View.GONE else View.VISIBLE
            if (invite == null) return
            val seconds = invite.timeoutMs / 1000
            if (invite.waiting) {
                title.text = "Private call with ${invite.peerName}"
                detail.text = "Accepted. Waiting for the current transmission to finish."
            } else if (invite.incoming) {
                title.text = "📞 ${invite.peerName} invites you to a private call"
                detail.text = (if (state.session != null) "Your current conversation can continue. " else "") +
                    "The invitation expires after $seconds s."
            } else {
                title.text = "📞 Calling ${invite.peerName}…"
                detail.text = "Waiting for ${invite.peerName} to accept. " +
                    "The invitation expires after $seconds s."
            }
            answers.visibility = if (invite.incoming && !invite.waiting) View.VISIBLE else View.GONE
            cancel.visibility = if (invite.incoming) View.GONE else View.VISIBLE
        }
    }

    private companion object {
        const val REQUEST_CONNECT = 1
        const val REQUEST_MIC = 2
        const val REQUEST_NOTIFICATIONS = 3
        const val REQUEST_UPDATE_NOTIFICATIONS = 4
        const val LOCAL_NETWORK = "android.permission.ACCESS_LOCAL_NETWORK"
        // MIC, not VOICE_COMMUNICATION: half-duplex PTT needs no echo cancellation, and on the Galaxy A17
        // VOICE_COMMUNICATION captured ~40 dB lower than MIC (see DECISIONS.md, AUD-01).
        const val DEFAULT_AUDIO_SOURCE = "mic"
    }
}
