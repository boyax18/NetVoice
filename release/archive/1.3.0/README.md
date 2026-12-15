# NetVoice 1.3.0 (archived, superseded)

`NetVoice-1.3.0.apk` is the 1.3.0 build (versionCode 8) that was distributed before the updater existed. It was
previously committed as `release/NetVoice.apk` and was moved here unchanged for NetVoice 1.4.0, whose official
file name is `netvoice.apk`.

- SHA-256: `ba72a1cd83a3d99d488b10bca1727a535df56d628a275635f17f51c4fcdc9cff` (see `SHA256SUMS.txt`).
- Signed with the Android **debug** certificate
  `60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167`, not the NetVoice production key.

Because of that signature, Android cannot update 1.3.0 in place to a production-signed 1.4.0 or later. Phones
running 1.3.0 must uninstall it once and install from https://boyax18.github.io/NetVoice/ (the saved username
and server address are removed by the uninstall). See `documentation/DECISIONS.md` (D-UPD-02).

Keep this file for rollback and history only; do not distribute it as a current release.
