#!/usr/bin/env python3
"""Pop 3D as a desktop app: the same page in its own window, with no browser tab and no terminal.

  python pop3d_app.py [videos ...]      # what the launchers run
  python pop3d_app.py --browser         # use a browser tab instead (same as running pop3d.py)
  python pop3d_app.py --shortcut        # Windows: add Pop 3D to the Start menu

The window is pywebview (Edge WebView2 on Windows, WebKit on macOS). It is installed on first run into its
own small Python environment inside the Pop 3D data folder, so the system Python stays untouched. If that
can't be done, Pop 3D opens in a browser tab instead.

Two stages: started from a launcher this file prepares that environment (in the terminal, so progress and
errors are visible), then starts itself again with --child inside it, windowless, and gets out of the way.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pop3d

HERE = Path(__file__).resolve().parent
ENV = pop3d.HOME / "app-env"
LOG = pop3d.HOME / "pop3d.log"
ICON = HERE / "assets" / "pop3d.ico"
WIN = os.name == "nt"
PACKAGED = (HERE.parent / "Pop 3D.exe").exists()  # installed: Pop 3D.exe starts this file with --child in its own Python
VIDEO_TYPES = ("Videos (" + ";".join("*" + e for e in sorted(pop3d.VIDEO_EXT)) + ")", "All files (*.*)")


def env_python(windowed=False):
    if WIN:
        return ENV / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    return ENV / "bin" / "python"


def have_window_env():
    py = env_python()
    return py.exists() and subprocess.run([str(py), "-c", "import webview"], capture_output=True).returncode == 0


def make_window_env():
    if have_window_env():
        return True
    print("Setting up the Pop 3D window (one time, about a minute) ...", flush=True)
    try:
        ENV.parent.mkdir(parents=True, exist_ok=True)
        if not env_python().exists():
            subprocess.run([sys.executable, "-m", "venv", str(ENV)], check=True)
        # Python 3.9 on a Mac (Apple's own python3): PyObjC 12 dropped 3.9, but pip still picks its yanked
        # source release and fails to build it. 11.x has ready-made wheels.
        old_mac = ["pyobjc-core<12"] if sys.platform == "darwin" and sys.version_info < (3, 10) else []
        subprocess.run([str(env_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q",
                        "pywebview>=5.3,<7"] + old_mac, check=True)
        return have_window_env()
    except Exception as e:
        print(f"Couldn't set up the app window ({e}). Opening Pop 3D in your browser instead.", flush=True)
        return False


def alert(msg, question=False):
    """A message box, for when there is no terminal to print to. Returns True for Yes."""
    if WIN:
        import ctypes
        MB_YESNO_QUESTION, MB_OK_WARNING, MB_TOPMOST, IDYES = 0x24, 0x30, 0x40000, 6
        return ctypes.windll.user32.MessageBoxW(None, str(msg), "Pop 3D",
                                                (MB_YESNO_QUESTION if question else MB_OK_WARNING) | MB_TOPMOST) == IDYES
    print(msg, file=sys.stderr)
    return False


def add_shortcut():
    """Windows: a Start menu entry that opens the app directly, with no terminal window at all."""
    if not WIN:
        return "Shortcuts are only set up on Windows."
    lnk = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Pop 3D.lnk"
    target = env_python(windowed=True) if have_window_env() else Path(sys.executable).with_name("pythonw.exe")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:P3_LNK);$s.TargetPath=$env:P3_TARGET;"
          "$s.Arguments=$env:P3_ARGS;$s.WorkingDirectory=$env:P3_DIR;$s.IconLocation=$env:P3_ICON;"
          "$s.Description='Turn any video into 3D';$s.Save()")
    env = dict(os.environ, P3_LNK=str(lnk), P3_TARGET=str(target), P3_ARGS=f'"{HERE / "pop3d_app.py"}"',
               P3_DIR=str(HERE), P3_ICON=str(ICON))
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True)
    return "Added to the Start menu" if r.returncode == 0 and lnk.exists() else "Couldn't add the shortcut"


def extra_args(ap):
    ap.add_argument("--browser", action="store_true", help="open in a browser tab instead of the app window")
    ap.add_argument("--shortcut", action="store_true", help="Windows: add Pop 3D to the Start menu and exit")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)


# ------------------------------------------------------------------ stage 1: in the terminal

def launch(a):
    if a.shortcut:
        print(add_shortcut())
        return
    try:
        pop3d.need_ffmpeg()
    except SystemExit as e:
        if sys.stdout is None:  # started from the Start menu: nowhere to print
            alert(e.code)
        raise
    pop3d.adopt_old_home()  # before anything creates the new data folder
    videos = [str(Path(v.strip('"')).resolve()) for v in a.videos]
    if a.browser or not make_window_env():
        sys.argv = [sys.argv[0]] + videos + ["--port", str(a.port), "--out", a.out]
        return pop3d.main()
    cmd = [str(env_python(windowed=True)), str(HERE / "pop3d_app.py"), "--child"] + videos + \
          ["--port", str(a.port), "--out", a.out] + (["--selftest"] if a.selftest else [])
    if not WIN:
        os.execv(cmd[0], cmd)  # stay in the foreground, so the Mac launcher's caffeinate keeps the computer awake
    pop3d.HOME.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 1 << 20:
        LOG.unlink()
    with open(LOG, "ab") as log:
        subprocess.Popen(cmd, stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=str(HERE), close_fds=True,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


# ------------------------------------------------------------------ stage 2: the window

def hide_console_windows():
    """Windowless on Windows, every ffmpeg / ffprobe / converter process would flash a console. Stop that."""
    real = subprocess.Popen

    class Quiet(real):
        def __init__(self, *args, **kw):
            kw["creationflags"] = kw.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            super().__init__(*args, **kw)
    subprocess.Popen = Quiet


def set_window_icon(win):
    try:
        import ctypes
        u = ctypes.windll.user32
        u.LoadImageW.restype = ctypes.c_void_p
        u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE, WM_SETICON = 1, 0x10, 0x40, 0x80
        hwnd = int(win.native.Handle.ToInt64())
        for which, size in ((0, 16), (1, 0)):  # small (title bar), big (taskbar, Alt+Tab)
            h = u.LoadImageW(None, str(ICON), IMAGE_ICON, size, size, LR_LOADFROMFILE | (0 if size else LR_DEFAULTSIZE))
            if h:
                u.SendMessageW(hwnd, WM_SETICON, which, h)
    except Exception as e:
        pop3d.log(f"couldn't set the window icon: {e}")


def mac_confirm_close(q):
    """Mac: the closing event runs on the main thread, where pywebview's own dialog would wait for itself forever
    (the window froze). Ask with AppKit directly. Returns True to close; Return keeps converting."""
    import AppKit
    box = AppKit.NSAlert.alloc().init()
    box.setMessageText_("Pop 3D")
    box.setInformativeText_(q)
    box.addButtonWithTitle_("Keep converting")
    box.addButtonWithTitle_("Close and stop")
    return box.runModal() == AppKit.NSAlertSecondButtonReturn


def run_app(a):
    if sys.stdout is None:  # windowless with nothing attached (the installed app): keep a log instead
        pop3d.adopt_old_home()
        pop3d.HOME.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 1 << 20:
            LOG.unlink()
        sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)
    if WIN:
        hide_console_windows()
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pop3D.App")  # own taskbar button and icon
        except Exception:
            pass
    import webview
    from webview.dom import DOMEventHandler

    try:
        got = pop3d.start(a, ask=lambda q: alert(q, question=True))
    except SystemExit as e:
        if e.code not in (None, 0):
            alert(e.code)
        raise
    if not got:
        return  # a copy that is already running took the videos and came to the front
    srv, st, url = got
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pop3d.log(f"Pop 3D window on {url}  (outputs: {st.out_dir})")
    win = webview.create_window("Pop 3D", url, width=1240, height=920, min_size=(860, 600),
                                background_color="#0f0e0c", text_select=True)

    def add_paths(paths):
        n = 0
        for p in paths:
            p = Path(p)
            if not p.is_file() or p.suffix.lower() not in pop3d.VIDEO_EXT:
                continue
            p = p.resolve()
            with st.lock:
                already = any(Path(f["path"]) == p for f in st.files.values())
            if not already:
                st.add_and_sample(p)
                n += 1
        return n

    def pick():  # the system's own file dialog: videos are added where they are, never copied
        return add_paths(win.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=VIDEO_TYPES) or [])

    def focus():
        win.restore()
        win.show()
        return True

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        add_paths([f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")])

    def on_loaded():
        win.dom.document.events.drop += DOMEventHandler(on_drop, True, False)
        if a.selftest:
            state = json.loads(urllib.request.urlopen(url + "api/state", timeout=10).read())
            title = win.evaluate_js("document.title")
            brand = win.evaluate_js("document.querySelector('.brand').textContent")
            pop3d.log(f"selftest: title={title!r} brand={brand!r} app={state['app']}")
            win.destroy()

    def on_closing():
        with st.lock:
            busy = [j["name"] for j in st.jobs if j["kind"] == "render" and j["status"] in ("queued", "starting", "running")]
        if busy:
            q = f"Pop 3D is still converting {busy[0]}.\n\nClose it and stop the conversion?"
            if WIN:
                ok = alert(q, question=True)
            elif sys.platform == "darwin":
                ok = mac_confirm_close(q)
            else:
                ok = win.create_confirmation_dialog("Pop 3D", q)
            if not ok:
                return False

    pop3d.APP.update(pick=pick, focus=focus, quit=win.destroy)
    if WIN:
        if not PACKAGED:  # the installer makes its own shortcuts
            pop3d.APP["shortcut"] = add_shortcut
        win.events.shown += lambda: ICON.exists() and set_window_icon(win)
    win.events.loaded += on_loaded
    win.events.closing += on_closing
    webview.start()
    pop3d.stop(st)
    srv.shutdown()


def main():
    a = pop3d.parse_args(extra=extra_args)
    if a.child:
        try:
            run_app(a)
        except Exception:
            import traceback
            traceback.print_exc()
            last = traceback.format_exc(limit=1).strip().splitlines()[-1]
            alert("Pop 3D couldn't start." + chr(10) * 2 + last + chr(10) * 2 + f"Details are in {LOG}")
            raise
    else:
        launch(a)


if __name__ == "__main__":
    main()
