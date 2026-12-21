#!/usr/bin/env python3
"""AI Code Dash in one process: the dashboard, the Telegram bot (when bot.json has a token) and a tray icon.

    pythonw app.py [--open] [--port 4848]        (start.bat)

Tray menu: open the dashboard, bot reports on/off (turn on when away from the PC), start with Windows, quit.
Needs pystray and Pillow (pip install pystray pillow); server.py and bot.py still run on their own without them.
"""
import sys
import threading
import time
import webbrowser
import winreg
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)   # packaged as AICodeDash.exe (build.bat)
HERE = Path(sys.executable if FROZEN else __file__).resolve().parent
if sys.stdout is None:   # pythonw has no console: log to a file instead
    sys.stdout = sys.stderr = open(HERE / "aicodedash.log", "a", encoding="utf-8", buffering=1)

import pystray                      # noqa: E402
from PIL import Image, ImageDraw    # noqa: E402

import bot                          # noqa: E402
import server                       # noqa: E402

NAME, RUN_KEY = "AI Code Dash", r"Software\Microsoft\Windows\CurrentVersion\Run"
COMMAND = (f'"{sys.executable}" --tray' if FROZEN
           else f'"{Path(sys.executable).with_name("pythonw.exe")}" "{HERE / "app.py"}"')
# A double-clicked exe opens the dashboard; the "start with Windows" entry (--tray) stays quiet.
OPEN = "--open" in sys.argv or (FROZEN and "--tray" not in sys.argv)


def startup():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, NAME)[0] == COMMAND
    except OSError:
        return False


def set_startup(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, COMMAND)
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass


def away():
    return bool(bot.TOKEN and bot.CHAT) and bot.state["alerts"]


def image(on):
    """The app's icon; a green dot while bot reports are on."""
    im = Image.open(HERE / "icon.ico").ico.getimage((64, 64)).convert("RGBA")
    if on:
        ImageDraw.Draw(im).ellipse((38, 0, 64, 26), fill=(46, 160, 67), outline="white", width=3)
    return im


def show(icon, on):
    icon.icon, icon.title = image(on), NAME + (" · گزارش ربات روشن" if on else "")


def watch(icon):
    """Follow report switches made from Telegram (🔔 گزارش) as well as from the menu."""
    last = None
    while True:
        if away() != last:
            last = away()
            show(icon, last)
        time.sleep(2)


def quit_app(icon):
    for run in bot.live_runs():
        run.stop()
    if bot.TOKEN and bot.CHAT:
        bot.send("⏹ AI Code Dash بسته شد؛ ربات تا اجرای دوباره جواب نمی‌دهد.")
    icon.stop()


def main():
    srv = server.bind()
    if not srv:          # another copy is already running
        if OPEN:
            webbrowser.open(server.URL)
        return
    server.INDEX.refresh()
    threading.Thread(target=server.ALL.refresh, daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    has_bot = bool(bot.TOKEN)
    if has_bot:
        threading.Thread(target=bot.main, daemon=True).start()
    if OPEN:
        webbrowser.open(server.URL)
    menu = pystray.Menu(
        pystray.MenuItem("📊  باز کردن داشبورد", lambda: webbrowser.open(server.URL), default=True),
        pystray.MenuItem("🔔  گزارش در ربات",
                         lambda: bot.set_alerts(not bot.state["alerts"], " (از آیکون کنار ساعت)"),
                         checked=lambda _: away(), enabled=bool(has_bot and bot.CHAT)),
        pystray.MenuItem("🚀  شروع با ویندوز", lambda: set_startup(not startup()), checked=lambda _: startup()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("🚪  خروج", quit_app),
    )
    icon = pystray.Icon(NAME, image(away()), NAME, menu)
    threading.Thread(target=watch, args=(icon,), daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
