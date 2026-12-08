# Project scope

## Goal

Build an offline Android Wi-Fi walkie-talkie that exchanges real-time voice between phones on the same local wireless network through a centralized Python server. Internet access is not required.

## Approved technologies

- Native Kotlin Android application.
- Python standard-library server.
- TCP sockets for control messages and UDP for voice.
- JSON control messages.
- Android `AudioRecord` and `AudioTrack` for the eventual audio engine.
- `WifiInfo` for wireless measurements.
- Gradle Wrapper, Git, ADB, Wireshark, and TShark for development and verification.

## Explicit exclusions

Do not introduce Flutter, React Native, a database, cloud services, or unnecessary frameworks. Do not implement the networking protocol, TCP/UDP services, audio engine, push-to-talk, or monitoring as part of ENV-03.

## ENV-03 deliverable

Initialize the independent repository, a minimal launchable native Android app, a no-network Python server entry point, development governance, and a 32-task implementation/verification tracker. Further work requires authorization for the next task, ENV-04.

## Verification constraint

One Samsung Galaxy A17 is available for environment and launch verification. A second physical phone is still required for later phone-to-phone voice testing.
