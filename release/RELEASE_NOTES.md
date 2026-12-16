# NetVoice 1.5.0

NetVoice 1.5.0 encrypts all communication between the app and the NetVoice server.

Important: NetVoice 1.5.0 works only with NetVoice server 1.5.0. Update after your NetVoice administrator has upgraded the server. If the server has not been upgraded yet, the app shows "Incompatible server version" and does not connect.

New
- Encrypted connection: the control connection (username, people list, invitations, push-to-talk) uses TLS, and voice uses AES-256-GCM encryption. Modified, replayed or injected packets are rejected, and a copied voice registration cannot redirect a phone's voice to another address.
- Verified server: before sending anything, NetVoice checks that the server holds a certificate from the NetVoice Communication CA for the address you entered. If the check fails, it shows "Server identity verification failed" with the reason, does not send your username, and never falls back to an unencrypted connection.
- Clear status: Connecting, Establishing secure connection, Secure connection established, and specific messages when the server identity, the encryption or the server version is wrong.
- Background Listening holds a wake lock while it keeps you connected, so a locked phone keeps receiving voice and invitations.

What encryption does not cover
- The NetVoice server decrypts and forwards voice, so this is not end-to-end encryption: whoever runs the server can hear the conversations.
- Usernames are not passwords: anyone with the app and access to the network can still join with an unused name.
- An observer of the network can still see when and how long a phone transmits, though not what is said.

Unchanged
- Voice still works on the local Wi-Fi network without internet, on TCP port 6000 and UDP port 6001. Groups, private calls, invitations, push-to-talk, Background Listening and automatic updates work as before.
- Updating from 1.4.0 installs in place and keeps your username, server address and settings.

If you have NetVoice 1.3.0 or earlier
- Uninstall the old NetVoice once, then install 1.5.0 from the download page. Later updates install in place.

Requirements: Android 8.0 (API 26) or newer, a NetVoice 1.5.0 server, and a correct date and time on the phone.
