package com.netvoice.app.ui

import android.content.Context
import android.content.res.ColorStateList
import android.text.format.Formatter
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.Switch
import android.widget.TextView
import com.netvoice.app.update.FailureKind
import com.netvoice.app.update.UpdateConfig
import com.netvoice.app.update.UpdatePhase
import com.netvoice.app.update.UpdateUiState
import java.text.DateFormat
import java.util.Date

/** Short status line and accent color, shared by the panel, the connection screen row and the lobby banner. */
internal fun updateSummary(state: UpdateUiState): Pair<String, Int> {
    val version = state.latest?.versionName.orEmpty()
    return when (state.phase) {
        UpdatePhase.IDLE -> (if (state.autoCheck) "Not checked yet" else "Automatic checks are off") to Palette.MUTED
        UpdatePhase.CHECKING -> "Checking for updates…" to Palette.AMBER
        UpdatePhase.UP_TO_DATE -> "NetVoice is up to date" to Palette.GREEN
        UpdatePhase.AVAILABLE -> "Update available: NetVoice $version" to Palette.AMBER
        UpdatePhase.DOWNLOADING -> "Downloading NetVoice $version… ${percent(state)}%" to Palette.BLUE
        UpdatePhase.VERIFYING -> "Verifying the update…" to Palette.BLUE
        UpdatePhase.READY_TO_INSTALL -> "Verified and ready to install" to Palette.GREEN
        UpdatePhase.PERMISSION_REQUIRED -> "Installation permission required" to Palette.AMBER
        UpdatePhase.INSTALLING -> "Installing — confirm on the Android screen" to Palette.BLUE
        UpdatePhase.INSTALLED -> "Updated to NetVoice ${state.installedName}" to Palette.GREEN
        UpdatePhase.INSTALL_FAILED -> "Installation failed" to Palette.RED
        UpdatePhase.OFFLINE -> "Internet unavailable" to Palette.AMBER
        UpdatePhase.VERIFICATION_FAILED -> "Update verification failed" to Palette.RED
        UpdatePhase.UNSUPPORTED -> "Update needs a newer Android version" to Palette.AMBER
        UpdatePhase.FAILED -> when (state.failure) {
            FailureKind.NOT_CONFIGURED -> "Automatic updates unavailable in this build" to Palette.RED
            FailureKind.NO_RELEASE -> "No stable release published yet" to Palette.MUTED
            FailureKind.REINSTALL_REQUIRED -> "Reinstall from the website to get updates" to Palette.AMBER
            FailureKind.CANCELLED -> "Download cancelled" to Palette.MUTED
            FailureKind.STORAGE -> "Not enough storage for the update" to Palette.RED
            else -> "Couldn't check for updates" to Palette.RED
        }
    }
}

private fun percent(state: UpdateUiState): Int =
    if (state.total <= 0) 0 else ((state.downloaded * 100) / state.total).toInt().coerceIn(0, 100)

/** Callbacks into the activity, which owns permissions, dialogs and the voice-session install gate. */
internal interface UpdateActions {
    fun check()
    fun updateNow()
    fun remindLater()
    fun cancelDownload()
    fun install()
    fun allowInstalls()
    fun allowNotifications()
    fun setAutomatic(enabled: Boolean)
    fun openWebsite()
}

/** Failures whose remedy is installing NetVoice from the official download website. */
private val WEBSITE_REMEDIES = setOf(
    FailureKind.REINSTALL_REQUIRED, FailureKind.NOT_CONFIGURED, FailureKind.UNSUPPORTED_METADATA, FailureKind.PERMISSION_DENIED,
)

/** "Application Updates" section of the Settings screen. */
internal class UpdatePanel(private val context: Context, private val actions: UpdateActions) {
    val root: LinearLayout = context.vertical()
    private val installed = valueRow("Installed version")
    private val latest = valueRow("Latest available")
    private val lastCheck = valueRow("Last successful check")
    private val statusBox = context.card()
    private val statusTitle = context.label("", 17f, Palette.TEXT, bold = true)
    private val statusDetail = context.label("", 14f, Palette.MUTED)
    private val message = context.label("", 14f, Palette.TEXT)
    private val technical = context.label("", 12f, Palette.MUTED)
    private val progress = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
        max = 1000
        progressTintList = ColorStateList.valueOf(Palette.GREEN)
        progressBackgroundTintList = ColorStateList.valueOf(Palette.BORDER)
    }
    private val progressText = context.label("", 13f, Palette.MUTED)
    private val checkButton = context.actionButton("Check for Updates", Palette.BLUE, filled = false) { actions.check() }
    private val updateButton = context.actionButton("Update Now", Palette.GREEN) { actions.updateNow() }
    private val remindButton = context.actionButton("Remind Me Later", Palette.MUTED, filled = false) { actions.remindLater() }
    private val cancelButton = context.actionButton("Cancel download", Palette.RED, filled = false) { actions.cancelDownload() }
    private val installButton = context.actionButton("Install update", Palette.GREEN) { actions.install() }
    private val permissionButton = context.actionButton("Allow installs from NetVoice", Palette.AMBER) { actions.allowInstalls() }
    private val websiteButton = context.actionButton("Open download website", Palette.BLUE, filled = false) { actions.openWebsite() }
    private val notificationsHint = context.label(
        "Notifications are off, so NetVoice can't alert you about new versions.", 13f, Palette.AMBER,
    )
    private val notificationsButton =
        context.actionButton("Allow notifications", Palette.AMBER, filled = false) { actions.allowNotifications() }
    private val autoSwitch = Switch(context).apply {
        text = "Automatic update notifications"
        setTextColor(Palette.TEXT)
        textSize = 16f
        minHeight = context.dp(48)
        setOnClickListener { actions.setAutomatic(isChecked) }
    }
    private val notesTitle = context.label("", 16f, Palette.TEXT, bold = true)
    private val notes = context.label("", 14f, Palette.TEXT).apply { setTextIsSelectable(true) }
    private val channelNote = context.label("", 13f, Palette.AMBER)

    init {
        val info = context.card()
        info.addView(installed.first)
        info.addView(latest.first.margins(top = 8))
        info.addView(lastCheck.first.margins(top = 8))
        root.addView(info)

        statusBox.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        statusBox.addView(statusTitle)
        statusBox.addView(statusDetail.margins(top = 4))
        statusBox.addView(progress.margins(top = 10))
        statusBox.addView(progressText.margins(top = 2))
        statusBox.addView(message.margins(top = 8))
        statusBox.addView(technical.margins(top = 6))
        root.addView(statusBox.margins(top = 12))

        root.addView(updateButton.margins(top = 12))
        root.addView(installButton.margins(top = 12))
        root.addView(permissionButton.margins(top = 12))
        root.addView(websiteButton.margins(top = 8))
        root.addView(cancelButton.margins(top = 8))
        root.addView(remindButton.margins(top = 8))
        root.addView(checkButton.margins(top = 8))

        val auto = context.card()
        auto.addView(autoSwitch)
        auto.addView(
            context.label(
                "Checks about every 15 minutes while internet is available. Android may delay background checks " +
                    "to save battery.",
                13f, Palette.MUTED,
            ),
        )
        auto.addView(notificationsHint.margins(top = 8))
        auto.addView(notificationsButton.margins(top = 8))
        root.addView(auto.margins(top = 16))

        root.addView(notesTitle.margins(top = 20))
        root.addView(notes.margins(top = 6))
        root.addView(
            context.label(
                "Updates come only from the official NetVoice release page on GitHub and need internet " +
                    "(Wi-Fi or mobile data). Each update is checked for its release signature, SHA-256 checksum, " +
                    "package name and signing certificate before Android installs it. Voice communication on the " +
                    "local network never needs the internet, and update checks never use the NetVoice server.",
                13f, Palette.MUTED,
            ).margins(top = 20),
        )
        root.addView(channelNote.margins(top = 8))
    }

    private fun valueRow(title: String): Pair<View, TextView> {
        val row = context.horizontal()
        row.addView(context.label(title, 14f, Palette.MUTED), LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val value = context.label("", 14f, Palette.TEXT, bold = true)
        row.addView(value)
        return row to value
    }

    fun render(state: UpdateUiState) {
        installed.second.text = "${state.installedName.ifEmpty { "—" }} (${state.installedCode})"
        val metadata = state.latest
        latest.second.text = when {
            metadata == null -> "Not known yet"
            else -> "${metadata.versionName} (${metadata.versionCode})"
        }
        lastCheck.second.text = if (state.lastSuccessfulCheck > 0) {
            DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(state.lastSuccessfulCheck))
        } else {
            "Never"
        }

        val (title, color) = updateSummary(state)
        statusTitle.text = title
        statusTitle.setTextColor(color)
        statusBox.background = context.rounded(Palette.SURFACE, 14, color)
        statusDetail.text = detail(state)
        statusDetail.visibility = if (statusDetail.text.isNullOrEmpty()) View.GONE else View.VISIBLE

        val downloading = state.phase == UpdatePhase.DOWNLOADING
        progress.visibility = if (downloading || state.phase == UpdatePhase.VERIFYING) View.VISIBLE else View.GONE
        progress.isIndeterminate = state.phase == UpdatePhase.VERIFYING || state.total <= 0
        if (state.total > 0) progress.progress = ((state.downloaded * 1000) / state.total).toInt().coerceIn(0, 1000)
        progressText.visibility = if (downloading && state.total > 0) View.VISIBLE else View.GONE
        progressText.text = "${Formatter.formatShortFileSize(context, state.downloaded)} of " +
            "${Formatter.formatShortFileSize(context, state.total)} (${percent(state)}%)"

        message.text = state.message.orEmpty()
        message.visibility = if (state.message.isNullOrEmpty()) View.GONE else View.VISIBLE
        val showTechnical = state.failure != null && !state.detail.isNullOrEmpty()
        technical.text = if (showTechnical) "Details: ${state.detail}" else ""
        technical.visibility = if (showTechnical) View.VISIBLE else View.GONE

        val busy = state.phase == UpdatePhase.CHECKING || state.inFlow
        checkButton.isEnabled = !busy
        checkButton.alpha = if (busy) 0.5f else 1f
        checkButton.text = if (state.phase == UpdatePhase.CHECKING) "Checking…" else "Check for Updates"
        val offerDownload = state.updateAvailable && !busy && state.phase != UpdatePhase.UNSUPPORTED
        updateButton.visibility = if (offerDownload) View.VISIBLE else View.GONE
        remindButton.visibility = if (offerDownload && state.phase == UpdatePhase.AVAILABLE && !state.snoozed) View.VISIBLE else View.GONE
        cancelButton.visibility = if (downloading) View.VISIBLE else View.GONE
        installButton.visibility = if (state.phase == UpdatePhase.READY_TO_INSTALL) View.VISIBLE else View.GONE
        permissionButton.visibility = if (state.phase == UpdatePhase.PERMISSION_REQUIRED) View.VISIBLE else View.GONE
        websiteButton.visibility = if (state.failure in WEBSITE_REMEDIES) View.VISIBLE else View.GONE

        autoSwitch.isChecked = state.autoCheck
        autoSwitch.isEnabled = state.configured
        val showNotificationHint = state.autoCheck && !state.notificationsAllowed
        notificationsHint.visibility = if (showNotificationHint) View.VISIBLE else View.GONE
        notificationsButton.visibility = if (showNotificationHint) View.VISIBLE else View.GONE

        if (metadata != null && metadata.releaseNotes.isNotBlank()) {
            notesTitle.text = "Release notes — NetVoice ${metadata.versionName}"
            notes.text = metadata.releaseNotes.trim()
            notesTitle.visibility = View.VISIBLE
            notes.visibility = View.VISIBLE
        } else {
            notesTitle.visibility = View.GONE
            notes.visibility = View.GONE
        }
        channelNote.text = if (state.channel == UpdateConfig.TEST) {
            "Update-test build: this copy follows the isolated test channel, not stable releases."
        } else {
            ""
        }
        channelNote.visibility = if (state.channel == UpdateConfig.TEST) View.VISIBLE else View.GONE
    }

    private fun detail(state: UpdateUiState): String {
        state.failure?.let { return it.userMessage }
        val metadata = state.latest
        return when (state.phase) {
            UpdatePhase.IDLE -> "Tap Check for Updates. An internet connection is needed."
            UpdatePhase.CHECKING -> "Contacting the official NetVoice release page."
            UpdatePhase.UP_TO_DATE -> "You have the latest stable version."
            UpdatePhase.AVAILABLE -> metadata?.let {
                "NetVoice ${it.versionName} (${Formatter.formatShortFileSize(context, it.apkSize)}) is ready to download. " +
                    "Installing may briefly disconnect NetVoice."
            }.orEmpty()
            UpdatePhase.DOWNLOADING -> "Downloading from GitHub. You can keep using NetVoice."
            UpdatePhase.VERIFYING -> "Checking the release signature, SHA-256 checksum, package name and signing certificate."
            UpdatePhase.READY_TO_INSTALL -> "Signature, checksum, package and signing certificate verified. Android will ask " +
                "you to confirm. NetVoice closes while it installs and any LAN connection ends."
            UpdatePhase.INSTALLING -> "Android is installing the update. Confirm when asked."
            UpdatePhase.INSTALLED -> "Android keeps NetVoice's saved settings during an in-place update."
            else -> ""
        }
    }
}
