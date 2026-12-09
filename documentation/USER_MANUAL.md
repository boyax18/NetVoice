# NetVoice user manual

NetVoice turns your Android phone into a walkie-talkie that works over an approved local Wi-Fi network, **without internet or mobile data**.

## Before you start

- Connect to the Wi-Fi that can reach the NetVoice laptop. A permitted route can also reach a server on another local network.
- Ask the coordinator for the current **server IP address** shown in the laptop's console.
- Keep NetVoice open on screen while using it. If you switch to another app or turn off the screen, NetVoice pauses and reconnects when you come back.

## 1. Connect

1. Open **NetVoice**.
2. Enter your **Username** (1–24 letters, digits, spaces, `.`, `_` or `-`). Everyone sees this name.
3. Enter the **Server IP address**.
4. Tap **Connect**. Allow **Microphone** access so you can talk. On Android 17, also allow **local network** access.

The app remembers your username and server address next time.

If the laptop's IP changes, replace the saved **Server IP address** with the current one from the server console, then tap **Connect** or **Connect now**. During automatic retries, the app shows this form so you can change the IP immediately. **Cancel reconnect** stops the retries.

## 2. Choose who to talk to

After connecting you see two lists:

- **Group channels** — tap a group (for example *General*, *Staff*, *Trainees*) to join it. Everyone in the group hears whoever is speaking.
- **People** — tap a person to **invite** them to a **private call**. Only the two of you hear each other once it starts.
  - While the invitation is pending, a banner shows **Calling … — Cancel invitation**. You both stay in your groups and keep hearing them.
  - The invited person sees **… invites you to a private call** with **Accept** and **Decline** (the phone vibrates).
  - The call starts only when they tap **Accept**. An unanswered invitation expires after 30 s.
  - You cannot invite someone who is speaking, already in a private call, or answering another invitation.
  - When either of you taps **End private call**, both of you return to the group you were in before the call.

Status labels: *Available*, *In General*, *In a private call*, *Speaking*, *Invitation sent · waiting for an answer*, *Invites you to a private call*. A red dot means someone is speaking; an amber dot marks a pending invitation.

You can be in one group or one private call at a time. Choosing another group moves you there. To invite someone else, end your private call first.

## 3. Talk

On the talk screen:

1. **Press and hold** the round button. It turns amber (**WAITING…**) while the server checks the channel, then red (**TALKING**) and the phone vibrates. Speak normally, 10–20 cm from the phone.
2. **Release** the button to stop and listen.

Only one person can talk at a time in a channel. If someone else is talking, the button shows **BUSY** and the screen shows who is speaking; wait for "Channel clear". Each turn is limited (60 s by default).

Incoming voice plays from the loudspeaker. Use the phone's **volume buttons** to adjust it.

## 4. Leave or disconnect

- **Leave channel** returns you to the lists. **End private call** returns both of you to your previous groups.
- **◀ Channels** shows the lists without leaving your channel.
- **Disconnect** signs you out.

## Messages you may see

| Message | Meaning |
|---|---|
| Waiting for Wi-Fi with an IPv4 address | Join the intended Wi-Fi. NetVoice resumes its connection attempt when Wi-Fi has an IPv4 address |
| Retrying (attempt …) | The app retries the saved IP. Replace it if the server console shows a different one. On reconnection to the saved IP, the app rejoins your group |
| Voice link connecting… | Control is connected while NetVoice waits for a reply from the server's voice port |
| X is speaking | Wait until the channel is clear |
| Talk time limit reached | Release and press again to continue |
| Microphone permission denied | You can listen but not talk; allow the microphone in Settings |
| X declined the private call / X did not answer | Your invitation ended; you are still in your group |
| You missed a private call invitation from X | An invitation expired after 30 s without an answer |
| X is speaking; try again when they finish | Accept was refused so nobody is cut off mid-sentence; the invitation stays open, so tap **Accept** again |
| Answer or cancel the current private call invitation first | Only one invitation at a time |
| Private call ended · back in General | The call ended and you returned to your previous group |

## Privacy notice

NetVoice voice is **not encrypted**. Anyone with access to the same network and the right tools could capture it. Do not use it for confidential information. NetVoice does not record or store voice messages.
