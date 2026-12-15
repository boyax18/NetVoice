"""ADB driver for the emulator checks (verifier-owned; first written for the BLR investigation).

Usage: python drive.py <step> [args...]. NV_WORK names the folder for evidence.log, observer.log and observer.cmd
(outside the repository); NV_APKS the folder holding the APKs to install. The observer is observer2.py.
"""
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

HERE = os.environ["NV_WORK"]
ADB = os.path.join(os.environ["LOCALAPPDATA"], "Android", "Sdk", "platform-tools", "adb.exe")
SERIAL = "emulator-5590"
PKG = "com.netvoice.app"
EVIDENCE = os.path.join(HERE, "evidence.log")
OBS_LOG = os.path.join(HERE, "observer.log")
OBS_CMD = os.path.join(HERE, "observer.cmd")


def log(text):
    line = f"{time.strftime('%H:%M:%S')} {text}"
    print(line, flush=True)
    with open(EVIDENCE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def adb(*args, check=False):
    r = subprocess.run([ADB, "-s", SERIAL, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode:
        raise RuntimeError(f"adb {args} failed: {r.stdout}{r.stderr}")
    return (r.stdout + r.stderr).replace("\r", "")


def sh(cmd):
    return adb("shell", cmd)


def nodes():
    for _ in range(5):
        out = sh("uiautomator dump /sdcard/nv-ui.xml >/dev/null 2>&1; cat /sdcard/nv-ui.xml")
        start = out.find("<?xml")
        if start >= 0:
            try:
                return list(ET.fromstring(out[start:out.rfind(">") + 1]).iter("node"))
            except ET.ParseError:
                pass
        time.sleep(1)
    raise RuntimeError("uiautomator dump failed")


def find(text=None, desc=None, cls=None, prefix=False, pkg=PKG):
    for n in nodes():
        if pkg and n.get("package") != pkg:
            continue
        if cls and n.get("class") != cls:
            continue
        t, d = n.get("text", ""), n.get("content-desc", "")
        if text is not None and not (t.startswith(text) if prefix else t == text):
            continue
        if desc is not None and not (d.startswith(desc) if prefix else d == desc):
            continue
        return n
    return None


def center(n):
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", n.get("bounds")))
    return (x1 + x2) // 2, (y1 + y2) // 2


def tap(n):
    x, y = center(n)
    sh(f"input tap {x} {y}")
    time.sleep(1)


def people():
    """The observer's latest People list (the other phone's view)."""
    last = "PEOPLE []"
    for line in open(OBS_LOG, encoding="utf-8"):
        if " PEOPLE " in line:
            last = line.strip()
    return last


def phone_visible():
    return "'Phone'" in people()


def wait_people(visible, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if phone_visible() == visible:
            return True
        time.sleep(0.5)
    return False


def watch(seconds, label):
    """Samples visibility every 5 s; returns True only if Phone stayed visible throughout."""
    ok = True
    t0 = time.time()
    while time.time() - t0 < seconds:
        if not phone_visible():
            ok = False
            log(f"  {label}: Phone NOT visible at +{time.time() - t0:.0f}s -> {people()}")
            break
        time.sleep(5)
    log(f"  {label}: stayed visible for {seconds}s = {ok}; observer: {people()}")
    return ok


def observer(cmd):
    with open(OBS_CMD, "a", encoding="utf-8") as f:
        f.write(cmd + "\n")
    time.sleep(1.5)


def service_state():
    out = sh(f"dumpsys activity services {PKG}")
    running = "ServiceRecord" in out and "NetVoiceService" in out
    fg = re.search(r"isForeground=(\w+)", out)
    return f"service={'running' if running else 'absent'} foreground={fg.group(1) if fg else '-'}"


def wakelock_state():
    out = sh("dumpsys power")
    held = [l.strip() for l in out.splitlines() if "NetVoice" in l]
    return held or ["no NetVoice wake lock"]


def mic_state():
    ops = sh(f"cmd appops get {PKG} RECORD_AUDIO").strip()
    policy = sh("dumpsys audio")
    recording = [l.strip() for l in policy.splitlines() if PKG in l and ("record" in l.lower() or "RecordActivityMonitor" in l)]
    return f"appops RECORD_AUDIO: {ops!r}; audio recording entries: {recording or 'none'}"


def diag_recv():
    out = adb("logcat", "-d", "-s", "NetVoice:I")
    vals = re.findall(r"diag udp sent=(\d+) recv=(\d+)", out)
    return (int(vals[-1][0]), int(vals[-1][1])) if vals else (0, 0)


def bl_switch():
    n = find(text="Background Listening")
    return None if n is None else n.get("checked") == "true"


def launch():
    sh(f"am start -n {PKG}/.MainActivity")
    time.sleep(2.5)


def home():
    sh("input keyevent KEYCODE_HOME")
    time.sleep(1)


def foreground_activity():
    out = sh("dumpsys activity activities")
    m = re.search(r"topResumedActivity=.*", out) or re.search(r"mResumedActivity.*", out)
    return m.group(0).strip() if m else "?"


# ------------------------------------------------------------------ steps
def step_install(apk, keep=""):
    if keep != "keep":
        log(f"uninstall: {adb('uninstall', PKG).strip()}")
    out = adb("install", "-r", "-g", os.path.join(os.environ["NV_APKS"], apk)).strip()
    log(f"install -r -g {apk}: {out.splitlines()[-1] if out else out}")
    ver = re.findall(r"versionName=\S+|versionCode=\d+", sh(f"dumpsys package {PKG}"))
    log(f"  installed: {sorted(set(ver))}")
    adb("logcat", "-c")


def step_state():
    launch()
    u = find(desc="Username", cls="android.widget.EditText")
    h = find(desc="Server IP address", cls="android.widget.EditText")
    log(f"state: Background Listening checked={bl_switch()} username={u.get('text') if u is not None else None!r} "
        f"host={h.get('text') if h is not None else None!r}")


def step_bl(value):
    want = value == "on"
    launch()
    cur = bl_switch()
    if cur is None:
        log("bl: switch not found"); return
    if cur != want:
        tap(find(text="Background Listening"))
    if find(text="Allow", pkg=None) is not None:  # notification permission prompt
        tap(find(text="Allow", pkg=None))
    log(f"bl: Background Listening checked={bl_switch()}")


def step_connect():
    launch()
    u = find(desc="Username", cls="android.widget.EditText")
    if u is not None and u.get("text") in ("", "e.g. Ana"):
        tap(u); sh("input text Phone"); time.sleep(0.5)
    h = find(desc="Server IP address", cls="android.widget.EditText")
    if h is not None and h.get("text") in ("", "IPv4 address from the server"):
        tap(h); sh("input text 10.0.2.2"); time.sleep(0.5)
    sh("input keyevent KEYCODE_ESCAPE")
    c = find(text="Connect")
    if c is None:
        log("connect: no Connect button (already connected?)")
    else:
        tap(c)
    log(f"connect: Phone visible to observer = {wait_people(True, 20)}; {people()}; {service_state()}")


def step_join(group):
    launch()
    n = find(text=group)
    if n is None:
        log(f"join: {group} not found"); return
    tap(n)
    time.sleep(2)
    log(f"join {group}: {people()}")


def step_home(seconds):
    log(f"HOME (Background Listening checked={bl_switch()})")
    home()
    log(f"  top: {foreground_activity()}")
    log(f"  {service_state()}; wakelock: {wakelock_state()}")
    watch(int(seconds), "after Home")


def step_recents(seconds):
    launch()
    log("RECENTS dismissal")
    sh("input keyevent KEYCODE_APP_SWITCH")
    time.sleep(2.5)
    size = re.search(r"(\d+)x(\d+)", sh("wm size"))
    w, h = int(size.group(1)), int(size.group(2))
    sh(f"input swipe {w // 2} {h // 2} {w // 2} {h // 10} 250")
    time.sleep(2)
    home()
    tasks = [l.strip() for l in sh("dumpsys activity recents").splitlines() if PKG in l and "Recent #" in l]
    acts = PKG + "/.MainActivity" in sh("dumpsys activity activities")
    log(f"  recents entries for app: {len(tasks)}; MainActivity still listed: {acts}")
    pid = sh(f"pidof {PKG}").strip()
    log(f"  process pid={pid or 'none'}; {service_state()}; wakelock: {wakelock_state()}")
    watch(int(seconds), "after recents dismissal")


def step_sleep(seconds, idle="idle"):
    log("SCREEN OFF" + (" + forced Doze" if idle == "idle" else ""))
    sh("input keyevent KEYCODE_SLEEP")
    time.sleep(2)
    if idle == "idle":
        sh("dumpsys battery unplug")
        log(f"  deviceidle: {sh('dumpsys deviceidle force-idle').strip()}")
    wake = re.search(r"mWakefulness=\w+", sh("dumpsys power"))
    log(f"  screen: {wake.group(0) if wake else '?'}; {service_state()}; wakelock: {wakelock_state()}")
    watch(int(seconds), "screen off")


def step_wake():
    sh("dumpsys deviceidle unforce")
    sh("dumpsys battery reset")
    sh("input keyevent KEYCODE_WAKEUP")
    time.sleep(1)
    sh("wm dismiss-keyguard")
    time.sleep(1)
    log(f"WAKE: {people()}")


def step_voice():
    before = diag_recv()
    observer("talk 3")
    time.sleep(5)
    after = diag_recv()
    log(f"VOICE: phone udp (sent, recv) before={before} after={after}; received {after[1] - before[1]} packets "
        f"from a 150-frame burst; top: {foreground_activity()}")


def step_invite():
    sh("cmd notification list >/dev/null")
    observer("call Phone")
    time.sleep(3)
    out = sh("dumpsys notification --noredact")
    found = [l.strip() for l in out.splitlines() if "invites you" in l]
    log(f"INVITE: notification lines: {found[:2] or 'none'}")
    return bool(found)


def step_accept():
    sh("cmd statusbar expand-notifications")
    time.sleep(2)
    n = find(text="Accept", pkg=None)
    if n is None:
        n = find(text="ACCEPT", pkg=None)
    if n is None:
        log("ACCEPT: action not found in shade")
    else:
        tap(n)
        time.sleep(2)
    sh("cmd statusbar collapse")
    log(f"ACCEPT: {people()}; top: {foreground_activity()}")


def step_mic():
    log(f"MIC: {mic_state()}")


def step_wifi(seconds):
    log("WIFI OFF")
    sh("svc wifi disable")
    gone = wait_people(False, int(seconds))
    log(f"  Phone removed after Wi-Fi loss within {seconds}s = {gone}; {people()}")
    sh("svc wifi enable")
    back = wait_people(True, 60)
    log(f"WIFI ON: Phone visible again within 60s = {back}; {people()}; {service_state()}")


def step_disconnect():
    launch()
    n = find(text="Disconnect")
    if n is None:
        log("DISCONNECT: button not found"); return
    tap(n)
    log(f"DISCONNECT: Phone removed = {wait_people(False, 10)}; {people()}; {service_state()}; "
        f"wakelock: {wakelock_state()}")


def step_forcestop():
    sh(f"am force-stop {PKG}")
    log(f"FORCE-STOP: Phone removed = {wait_people(False, 20)}; {people()}; {service_state()}")


def step_notif(value):
    sh(f"pm {'grant' if value == 'grant' else 'revoke'} {PKG} android.permission.POST_NOTIFICATIONS")
    log(f"POST_NOTIFICATIONS {value}: {sh(f'dumpsys package {PKG}') .count('POST_NOTIFICATIONS: granted=true')} granted entries")


def step_screen(label=""):
    texts = [n.get("text") for n in nodes() if n.get("package") == PKG and n.get("text")]
    log(f"SCREEN {label}: {texts}")


def step_logcat(pattern="NetVoice"):
    out = adb("logcat", "-d", "-v", "time")
    lines = [l for l in out.splitlines() if pattern in l]
    log(f"LOGCAT {pattern!r}: {len(lines)} lines; last: {lines[-6:]}")


def step_mark(*text):
    log("==== " + " ".join(text))


if __name__ == "__main__":
    globals()["step_" + sys.argv[1]](*sys.argv[2:])
