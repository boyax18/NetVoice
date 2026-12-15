# NetVoice 1.4.0

NetVoice 1.4.0 adds automatic application updates and a permanent download page.

New
- Application Updates in Settings: see the installed and latest versions and the last successful check, check for updates, read the release notes, and update with one tap.
- Update notifications: NetVoice checks the official GitHub release page about every 15 minutes while the phone has internet (Android may delay background checks to save battery). Choose Update Now or Remind Me Later, or turn the notifications off.
- Verified updates: before Android installs an update, NetVoice checks its release signature, SHA-256 checksum, package name, version and signing certificate. Android asks you to confirm every installation.
- Voice protection: an update never installs while you are talking, and NetVoice asks first when installing would end an active connection or call.
- Download page and QR code: https://boyax18.github.io/NetVoice/

Unchanged
- Voice communication still works on the local Wi-Fi network without internet, on TCP port 6000 and UDP port 6001. Update checks use the internet (Wi-Fi or mobile data) and never use the NetVoice server.

If you have NetVoice 1.3.0 or earlier
- Earlier versions were signed with a development key, so Android cannot update them in place. Uninstall the old NetVoice once, then install 1.4.0 from the download page. Uninstalling removes the saved username and server address; enter them again afterwards. Later updates install in place and keep your settings.

Requirements: Android 8.0 (API 26) or newer.
