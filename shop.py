from __future__ import annotations
import html
from datetime import datetime

from telegram import InlineKeyboardMarkup as Markup, Update
from telegram.constants import ParseMode
from telegram.ext import CallbackQueryHandler, ContextTypes

import config
import db
from ui import CATS, Btn, inr, main_menu

HTML = ParseMode.HTML
STATUS = {"active": "🟢 Active", "completed": "✅ Completed", "cancelled": "❌ Cancelled"}


def cat_title(cat: str) -> str:
    return CATS.get(cat, CATS["likes"])[0]


def product_line(p) -> str:
    if p["category"] == "credits":
        return f"{p['name']} · {inr(p['price'])} · {p['likes']} credits"
    return f"{p['name']} · {inr(p['price'])} · {p['days']}d"


def product_details(p) -> str:
    if p["category"] == "credits":
        return f"🪙 Credits: <b>{p['likes']}</b>\n🚚 Delivered manually to your Glory Bot account"
    return f"📅 Duration: <b>{p['days']} day(s)</b>\n❤️ Likes per day: <b>{p['likes']}</b>"


def order_card(o, for_admin: bool = False) -> str:
    t = datetime.fromtimestamp(o["created"]).strftime("%d %b %H:%M")
    head = f"📦 <b>Order #{o['id']}</b> · {STATUS.get(o['status'], o['status'])}\n🛍 {html.escape(o['name'])}\n"
    if o["category"] == "credits":
        return (head + f"🌐 Glory Bot account: <code>{html.escape(o['ff_uid'])}</code>\n"
                f"💰 {inr(o['price'])} · 🪙 {o['likes']} credits\n🕒 {t}")
    return (head + f"🎮 Free Fire UID: <code>{html.escape(o['ff_uid'])}</code>\n"
            f"💰 {inr(o['price'])} · ❤️ {o['likes']} likes/day · 📅 {o['days_done']}/{o['days']} days done\n🕒 {t}")


async def _show(q, text, kb):
    try:
        await q.message.edit_text(text, parse_mode=HTML, reply_markup=kb)
    except Exception:
        await q.message.reply_text(text, parse_mode=HTML, reply_markup=kb)


def _shop_back() -> Markup:
    return Markup([[Btn("⬅️ Shop", callback_data="shop")]])


async def on_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    u = q.from_user
    data = q.data
    await q.answer()
    db.upsert_user(u.id, u.username)

    if data == "shop":
        for k in ("buy_pid", "buy_uid"):
            ctx.user_data.pop(k, None)
        rows = [[Btn(CATS[c][0], callback_data=f"cat:{c}")] for c in CATS]
        rows.append([Btn("⬅️ Menu", callback_data="home")])
        await _show(q, f"🛒 <b>Shop</b>\n\n💎 Your balance: <b>{inr(db.balance(u.id))}</b>\n"
                       "Choose a category 👇", Markup(rows))

    elif data.startswith("cat:"):
        cat = data[4:]
        prods = db.list_products(category=cat)
        if not prods:
            await _show(q, f"{cat_title(cat)}\n\nNothing here right now. Check back soon!", _shop_back())
            return
        rows = [[Btn(product_line(p), callback_data=f"p:{p['id']}")] for p in prods]
        rows.append([Btn("⬅️ Shop", callback_data="shop")])
        await _show(q, f"<b>{cat_title(cat)}</b>\n\n💎 Balance: {inr(db.balance(u.id))}\nChoose a plan 👇", Markup(rows))

    elif data.startswith("p:"):
        p = db.get_product(int(data[2:]))
        if not p or not p["active"]:
            await _show(q, "This product is not available.", _shop_back())
            return
        text = (f"🛍 <b>{html.escape(p['name'])}</b>\n{cat_title(p['category'])}\n\n"
                f"💰 Price: <b>{inr(p['price'])}</b>\n{product_details(p)}\n\n"
                f"💎 Your balance: {inr(db.balance(u.id))}")
        rows = [[Btn("🛒 Buy Now", callback_data=f"buy:{p['id']}")]]
        if db.balance(u.id) < p["price"]:
            rows.insert(0, [Btn("➕ Add Money", callback_data="add")])
        rows.append([Btn("⬅️ Back", callback_data=f"cat:{p['category']}")])
        await _show(q, text, Markup(rows))

    elif data.startswith("buy:"):
        p = db.get_product(int(data[4:]))
        if not p or not p["active"]:
            await _show(q, "This product is not available.", _shop_back())
            return
        bal = db.balance(u.id)
        if bal < p["price"]:
            await _show(q, f"❌ Not enough balance.\nNeed {inr(p['price'])}, you have {inr(bal)}.",
                        Markup([[Btn("➕ Add Money", callback_data="add")], [Btn("⬅️ Shop", callback_data="shop")]]))
            return
        ctx.user_data.clear()
        ctx.user_data["buy_pid"] = p["id"]
        await _show(q, f"Send your <b>{CATS[p['category']][1]}</b> for\n<b>{html.escape(p['name'])}</b>.",
                    Markup([[Btn("❌ Cancel", callback_data="shop")]]))

    elif data.startswith("cf:"):
        pid, uid = ctx.user_data.get("buy_pid"), ctx.user_data.get("buy_uid")
        if pid != int(data[3:]) or not uid:
            await _show(q, "Session expired. Please start again.", _shop_back())
            return
        status, o = db.buy_product(u.id, pid, uid)
        ctx.user_data.clear()
        if status == "nobalance":
            await _show(q, "❌ Not enough balance.", Markup([[Btn("➕ Add Money", callback_data="add")]]))
            return
        if status != "ok":
            await _show(q, "❌ This product is no longer available.", _shop_back())
            return
        await _show(q, "✅ <b>Order placed!</b>\n\n" + order_card(o) +
                    f"\n\n💎 Balance: {inr(db.balance(u.id))}\n\nOur team will deliver it manually. "
                    "You'll get a message as soon as it's done.", main_menu(u.id))
        from admin import order_kb  # local import avoids a cycle
        for admin in config.ADMIN_IDS:
            try:
                await ctx.bot.send_message(
                    admin, "🆕 <b>New order</b>\n\n" + order_card(o, True) +
                    f"\n👤 User: {u.id} (@{html.escape(u.username or '-')})",
                    parse_mode=HTML, reply_markup=order_kb(o))
            except Exception:
                pass

    elif data == "myord":
        rows = db.user_orders(u.id)
        text = ("📦 <b>My Orders</b>\n\nNo orders yet." if not rows
                else "📦 <b>My Orders</b>\n\n" + "\n\n".join(order_card(o) for o in rows))
        await _show(q, text, Markup([[Btn("🛒 Shop", callback_data="shop"), Btn("⬅️ Menu", callback_data="home")]]))


async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    pid = ctx.user_data.get("buy_pid")
    if not pid or ctx.user_data.get("buy_uid"):
        return False
    val = update.message.text.strip()
    p = db.get_product(pid)
    if not p or not p["active"]:
        ctx.user_data.clear()
        await update.message.reply_text("This product is no longer available.",
                                        reply_markup=main_menu(update.effective_user.id))
        return True
    if p["category"] == "likes":
        if not val.isdigit() or not 8 <= len(val) <= 12:
            await update.message.reply_text("⚠️ Send a valid Free Fire UID (8-12 digits).")
            return True
    elif not 3 <= len(val) <= 64:
        await update.message.reply_text("⚠️ Send your Glory Bot username / email / ID (3-64 characters).")
        return True
    ctx.user_data["buy_uid"] = val
    label = "UID" if p["category"] == "likes" else "Account"
    await update.message.reply_text(
        f"🧾 <b>Confirm order</b>\n\n🛍 {html.escape(p['name'])}\n{label}: <code>{html.escape(val)}</code>\n"
        f"💰 Price: <b>{inr(p['price'])}</b> (from wallet)\n{product_details(p)}",
        parse_mode=HTML,
        reply_markup=Markup([[Btn("✅ Confirm & Pay", callback_data=f"cf:{pid}")],
                             [Btn("❌ Cancel", callback_data="shop")]]))
    return True


def register(app):
    app.add_handler(CallbackQueryHandler(on_cb, pattern=r"^(shop$|cat:|p:|buy:|cf:|myord$)"))
