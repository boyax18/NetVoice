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
- **People** — tap a person to request a **private call**. A call to someone marked **Idle · online** starts immediately when your channel is clear. Someone in a channel receives an invitation.
  - While the invitation is pending, a banner shows **Calling … — Cancel invitation**. You both stay in your groups and keep hearing them.
  - The invited person sees **… invites you to a private call** with **Accept** and **Decline** (the phone vibrates).
  - The invited person taps **Accept** to start the call or **Decline** to stay put. An unanswered invitation expires after 30 s. Tapping the caller's name brings the invitation back.
  - Wait until both affected channels are clear before starting a call. Someone who is speaking, in a private call, or handling another invitation is busy.
  - After the speaker releases PTT, either person can tap **End private call**. Each person returns to their previous channel or to the lobby if they were idle.

You can stay online in the lobby without joining a channel. You still appear in **People** and can start or receive private calls. If you tap **Leave channel** while someone is inviting you, that invitation closes. Their next call can reach you immediately. A red dot means someone is speaking, and an amber dot marks a pending invitation.

You can be in one group or one private call at a time. End your private call before joining a group or calling someone else.

## 3. Talk

On the talk screen:

1. **Press and hold** the round button. It turns amber (**WAITING…**) while the server checks the channel, then red (**TALKING**) and the phone vibrates. Speak normally, 10–20 cm from the phone.
2. **Release** the button to stop and listen.

Only one person can talk at a time in a channel. If someone else is talking, the button shows **BUSY** and the screen shows who is speaking; wait for "Channel clear". Each turn is limited (60 s by default).

Incoming voice plays from the loudspeaker. Use the phone's **volume buttons** to adjust it.

## 4. Leave or disconnect

- **Leave channel** returns you to the lobby, where you stay online. **End private call** restores each person's previous channel or lobby state.
- **◀ Channels** shows the lists. The current channel card means you are still in that channel. Tap **Leave channel** to become idle.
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
| X is speaking; try again when they finish | Wait for the current speaker to finish, then retry your request. Any pending invitation stays open |
| Answer or cancel the current private call invitation first | Only one invitation at a time |
| Private call ended · back in General | The call ended and you returned to your previous group |

## Privacy notice

NetVoice voice is **not encrypted**. Anyone with access to the same network and the right tools could capture it. Do not use it for confidential information. NetVoice does not record or store voice messages.
