from __future__ import annotations
from telegram import InlineKeyboardButton as _Btn, InlineKeyboardMarkup as Markup  # noqa: F401

import config

# Shop categories: key -> (title, what the buyer must send)
CATS = {
    "likes": ("❤️ Free Fire Likes", "Free Fire UID (8-12 digits)"),
    "credits": ("🪙 Glory Bot Credits", "Glory Bot website username / email / ID"),
}


def inr(n) -> str:
    return f"₹{n:,}" if isinstance(n, int) else f"₹{n}"


def _auto_style(text: str) -> str:
    if any(x in text for x in ("❌", "🗑", "⛔", "➖", "Cancel", "Delete", "Deduct")):
        return "danger"
    if any(x in text for x in ("✅", "➕", "Buy", "Confirm", "Add ", "Send")):
        return "success"
    return "primary"


def Btn(text: str, callback_data: str | None = None, url: str | None = None, style: str | None = None):
    """InlineKeyboardButton with a Telegram button colour (blue / green / red).
    Style is picked from the label unless given. Older Telegram apps simply ignore it."""
    return _Btn(text, callback_data=callback_data, url=url,
                api_kwargs={"style": style or _auto_style(text)})


def main_menu(uid=None) -> Markup:
    rows = [
        [Btn("➕ Add Money", callback_data="add"), Btn("👛 Balance", callback_data="bal")],
        [Btn("🛒 Shop", callback_data="shop"), Btn("📦 My Orders", callback_data="myord")],
        [Btn("📜 History", callback_data="hist"), Btn("❓ Help", callback_data="help")],
    ]
    if uid is not None and uid in config.ADMIN_IDS:
        rows.append([Btn("🛠 Admin Panel", callback_data="a:home")])
    return Markup(rows)


def back_menu() -> Markup:
    return Markup([[Btn("⬅️ Menu", callback_data="home")]])
