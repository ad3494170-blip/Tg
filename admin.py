from __future__ import annotations
import asyncio
import html
import logging
import time

from telegram import InlineKeyboardMarkup as Markup, Update
from telegram.constants import ParseMode
from telegram.error import RetryAfter
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

import config
import db
from shop import cat_title, order_card, product_details
from ui import CATS, Btn, inr

HTML = ParseMode.HTML
log = logging.getLogger("admin")

PANEL_TEXT = "🛠 <b>Admin Panel</b>\n\nChoose an option:"


def is_admin(uid: int) -> bool:
    return uid in config.ADMIN_IDS


def on_off(key: str) -> bool:
    return db.get_setting(key, "0") == "1"


def panel_kb() -> Markup:
    return Markup([
        [Btn("📊 Stats", callback_data="a:stats"), Btn("📦 Orders", callback_data="a:orders")],
        [Btn("🛍 Products", callback_data="a:prods"), Btn("👤 User Wallet", callback_data="a:wallet")],
        [Btn("📢 Broadcast", callback_data="a:bc"), Btn("⚙️ Settings", callback_data="a:set")],
        [Btn("⬅️ Menu", callback_data="home")],
    ])


def order_kb(o) -> Markup:
    rows = []
    if o["status"] == "active":
        if o["category"] == "credits":
            rows.append([Btn("✅ Delivered", callback_data=f"ao:day:{o['id']}")])
        else:
            rows.append([Btn(f"✅ Day sent ({o['days_done'] + 1}/{o['days']})", callback_data=f"ao:day:{o['id']}")])
        rows.append([Btn("❌ Cancel & refund", callback_data=f"ao:cancel:{o['id']}")])
    rows.append([Btn("📦 All orders", callback_data="a:orders"), Btn("🛠 Panel", callback_data="a:home")])
    return Markup(rows)


def qty_label(p) -> str:
    return "🪙 Credits" if p["category"] == "credits" else "❤️ Likes/day"


def product_kb(p) -> Markup:
    i = p["id"]
    rows = [[Btn("✏️ Name", callback_data=f"a:e:name:{i}"), Btn("💰 Price", callback_data=f"a:e:price:{i}")]]
    second = [Btn(qty_label(p), callback_data=f"a:e:likes:{i}")]
    if p["category"] == "likes":
        second.insert(0, Btn("📅 Days", callback_data=f"a:e:days:{i}"))
    rows.append(second)
    rows.append([Btn("⛔ Hide" if p["active"] else "✅ Show", callback_data=f"a:tgp:{i}"),
                 Btn("🗑 Delete", callback_data=f"a:del:{i}")])
    rows.append([Btn("⬅️ Products", callback_data="a:prods")])
    return Markup(rows)


def product_text(p) -> str:
    return (f"🛍 <b>#{p['id']} {html.escape(p['name'])}</b>\n{cat_title(p['category'])}\n\n"
            f"💰 Price: <b>{inr(p['price'])}</b>\n{product_details(p)}\n"
            f"Status: {'🟢 visible in shop' if p['active'] else '⛔ hidden'}")


def admin_order_text(o) -> str:
    u = db.get_user(o["tg_id"])
    who = f"{o['tg_id']} (@{html.escape((u['username'] if u else None) or '-')})"
    return order_card(o, True) + f"\n👤 User: {who}"


def wallet_text(u) -> str:
    return (f"👤 <b>User wallet</b>\n\nID: <code>{u['tg_id']}</code>\nUsername: @{html.escape(u['username'] or '-')}\n"
            f"💎 Balance: <b>{inr(u['balance'])}</b>")


def wallet_kb(uid: int) -> Markup:
    return Markup([[Btn("➕ Add money", callback_data=f"a:wadd:{uid}"), Btn("➖ Deduct money", callback_data=f"a:wsub:{uid}")],
                   [Btn("👤 Another user", callback_data="a:wallet"), Btn("🛠 Panel", callback_data="a:home")]])


async def _show(q, text, kb):
    try:
        await q.message.edit_text(text, parse_mode=HTML, reply_markup=kb)
    except Exception:
        try:
            await q.message.reply_text(text, parse_mode=HTML, reply_markup=kb)
        except Exception:
            pass


async def cmd_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    ctx.user_data.clear()
    await update.message.reply_text(PANEL_TEXT, parse_mode=HTML, reply_markup=panel_kb())


async def _send(bot, uid: int, text: str) -> bool:
    for _ in range(2):
        try:
            await bot.send_message(uid, text)
            return True
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except Exception:
            return False
    return False


async def _broadcast(bot, admin_id: int, text: str):
    ok = fail = 0
    for uid in db.user_ids():
        if await _send(bot, uid, text):
            ok += 1
        else:
            fail += 1
        await asyncio.sleep(0.05)
    try:
        await bot.send_message(admin_id, f"📢 Broadcast finished\n✅ Sent: {ok}\n❌ Failed: {fail}")
    except Exception:
        pass


async def on_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin(q.from_user.id):
        await q.answer("Not allowed", show_alert=True)
        return
    await q.answer()
    p = q.data.split(":")
    kind, act = p[0], p[1]

    # ---------- order actions (also used by the new-order notification)
    if kind == "ao":
        oid = int(p[2])
        o = db.get_order(oid)
        if not o:
            await _show(q, "Order not found.", panel_kb())
            return
        if act == "day":
            if o["status"] != "active":
                await q.answer("Order is not active.", show_alert=True)
                return
            if o["last_sent"] and time.time() - o["last_sent"] < 15:
                await q.answer("Already marked just now.", show_alert=True)
                return
            n = db.advance_order(oid)
            if n["category"] == "credits":
                msg = (f"✅ Order #{n['id']} delivered!\n🪙 {n['likes']} credits added to your Glory Bot "
                       f"account {n['ff_uid']}.\n\nThank you!")
            else:
                msg = (f"✅ Day {n['days_done']}/{n['days']} done!\n❤️ {n['likes']} likes sent to your "
                       f"Free Fire UID {n['ff_uid']} (order #{n['id']}).")
                if n["status"] == "completed":
                    msg += "\n\n🎉 Your plan is now complete. Thank you!"
            await _send(ctx.bot, n["tg_id"], msg)
            await _show(q, admin_order_text(n), order_kb(n))
        elif act == "cancel":
            if o["status"] != "active":
                await q.answer("Order is not active.", show_alert=True)
                return
            await _show(q, admin_order_text(o) + f"\n\n⚠️ Cancel and refund <b>{inr(db.refund_amount(o))}</b> "
                                                 "to the user?",
                        Markup([[Btn("✅ Yes, cancel", callback_data=f"ao:cx:{oid}")],
                                [Btn("⬅️ No", callback_data=f"a:o:{oid}")]]))
        elif act == "cx":
            res = db.cancel_order(oid)
            if not res:
                await q.answer("Order is not active.", show_alert=True)
                return
            o, refund = res
            await _send(ctx.bot, o["tg_id"], f"❌ Your order #{o['id']} was cancelled. "
                                              f"{inr(refund)} refunded to your wallet.")
            await _show(q, f"Order #{o['id']} cancelled. Refunded {inr(refund)}.", panel_kb())
        return

    # ---------- panel
    if act == "home":
        ctx.user_data.pop("ast", None)
        await _show(q, PANEL_TEXT, panel_kb())

    elif act == "stats":
        users, held, deposited, _ = db.stats()
        active = len(db.active_orders(500))
        await _show(q, f"📊 <b>Stats</b>\n\n👥 Users: {users}\n💎 Wallet balances: {inr(held)}\n"
                       f"💳 Total deposited: {inr(deposited)}\n📦 Active orders: {active}",
                    Markup([[Btn("⬅️ Panel", callback_data="a:home")]]))

    elif act == "orders":
        rows = db.active_orders()
        if not rows:
            await _show(q, "📦 <b>Active orders</b>\n\nNo active orders 🎉", Markup([[Btn("⬅️ Panel", callback_data="a:home")]]))
            return
        kb = []
        for o in rows:
            tag = "🪙" if o["category"] == "credits" else "❤️"
            prog = "" if o["category"] == "credits" else f" · {o['days_done']}/{o['days']}d"
            kb.append([Btn(f"{tag} #{o['id']} · {o['ff_uid'][:14]}{prog}", callback_data=f"a:o:{o['id']}")])
        kb.append([Btn("⬅️ Panel", callback_data="a:home")])
        await _show(q, "📦 <b>Active orders</b> (tap to open)", Markup(kb))

    elif act == "o":
        o = db.get_order(int(p[2]))
        if o:
            await _show(q, admin_order_text(o), order_kb(o))

    elif act == "prods":
        ctx.user_data.pop("ast", None)
        kb = []
        for x in db.list_products(active_only=False):
            em = "🪙" if x["category"] == "credits" else "❤️"
            kb.append([Btn(f"{'🟢' if x['active'] else '⛔'} {em} #{x['id']} {x['name']} · {inr(x['price'])}",
                           callback_data=f"a:p:{x['id']}")])
        kb.append([Btn("➕ Add product", callback_data="a:padd")])
        kb.append([Btn("⬅️ Panel", callback_data="a:home")])
        await _show(q, "🛍 <b>Products</b>\nTap a product to edit price, days, quantity or hide it.", Markup(kb))

    elif act == "padd":
        if len(p) == 2:
            await _show(q, "➕ <b>Add product</b>\n\nWhich category?",
                        Markup([[Btn("➕ ❤️ Free Fire Likes", callback_data="a:padd:likes")],
                                [Btn("➕ 🪙 Glory Bot Credits", callback_data="a:padd:credits")],
                                [Btn("⬅️ Back", callback_data="a:prods")]]))
        else:
            cat = p[2]
            ctx.user_data["ast"] = {"t": "padd", "cat": cat}
            fmt = ("<code>Name | price | days | likes per day</code>\n\nExample:\n<code>Free Fire Likes 7 Days | 99 | 7 | 100</code>"
                   if cat == "likes" else
                   "<code>Name | price | credits</code>\n\nExample:\n<code>Glory Bot 500 Credits | 199 | 500</code>")
            await _show(q, f"➕ <b>Add {cat_title(cat)}</b>\n\nSend in ONE line:\n{fmt}\n\n/cancel to stop",
                        Markup([[Btn("⬅️ Back", callback_data="a:prods")]]))

    elif act == "p":
        prod = db.get_product(int(p[2]))
        if prod:
            await _show(q, product_text(prod), product_kb(prod))

    elif act == "e":
        field, pid = p[2], int(p[3])
        prod = db.get_product(pid)
        ctx.user_data["ast"] = {"t": "pedit", "f": field, "id": pid}
        label = {"name": "new name", "price": "new price (₹, whole number)", "days": "new number of days",
                 "likes": "new number of credits" if prod and prod["category"] == "credits" else "new likes per day"}[field]
        await _show(q, f"✏️ Send the {label}.\n\n/cancel to stop", Markup([[Btn("⬅️ Back", callback_data=f"a:p:{pid}")]]))

    elif act == "tgp":
        prod = db.get_product(int(p[2]))
        if prod:
            db.update_product(prod["id"], "active", 0 if prod["active"] else 1)
            prod = db.get_product(prod["id"])
            await _show(q, product_text(prod), product_kb(prod))

    elif act == "del":
        await _show(q, "🗑 Delete this product permanently? (Past orders are kept.)",
                    Markup([[Btn("✅ Yes, delete", callback_data=f"a:delc:{p[2]}")],
                            [Btn("⬅️ No", callback_data=f"a:p:{p[2]}")]]))

    elif act == "delc":
        db.delete_product(int(p[2]))
        await _show(q, "Deleted.", Markup([[Btn("⬅️ Products", callback_data="a:prods")]]))

    # ---------- user wallet control
    elif act == "wallet":
        ctx.user_data["ast"] = {"t": "wuser"}
        await _show(q, "👤 <b>User Wallet</b>\n\nSend the user's <b>Telegram ID</b> or <b>@username</b>.\n"
                       "(IDs are shown in order notifications.)\n\n/cancel to stop",
                    Markup([[Btn("⬅️ Panel", callback_data="a:home")]]))

    elif act in ("wadd", "wsub"):
        uid = int(p[2])
        u = db.get_user(uid)
        if not u:
            await _show(q, "User not found.", panel_kb())
            return
        sign = 1 if act == "wadd" else -1
        ctx.user_data["ast"] = {"t": "wamt", "uid": uid, "sign": sign}
        await _show(q, wallet_text(u) + f"\n\nSend the amount to <b>{'ADD' if sign > 0 else 'DEDUCT'}</b> (whole ₹).\n\n/cancel to stop",
                    Markup([[Btn("⬅️ Back", callback_data=f"a:wv:{uid}")]]))

    elif act == "wv":
        u = db.get_user(int(p[2]))
        if u:
            await _show(q, wallet_text(u), wallet_kb(u["tg_id"]))

    # ---------- settings
    elif act == "set":
        await _show_settings(q)

    elif act == "tg":
        if p[2] in ("pay_online", "show_order_id"):
            db.set_setting(p[2], "0" if on_off(p[2]) else "1")
        await _show_settings(q)

    # ---------- broadcast
    elif act == "bc":
        ctx.user_data["ast"] = {"t": "bc"}
        await _show(q, f"📢 <b>Broadcast</b>\n\nSend the message to deliver to all {len(db.user_ids())} users "
                       "(plain text).\n\n/cancel to stop", Markup([[Btn("⬅️ Panel", callback_data="a:home")]]))

    elif act == "bcgo":
        text = ctx.user_data.pop("bc_text", None)
        if not text:
            await _show(q, "Nothing to send.", panel_kb())
            return
        asyncio.create_task(_broadcast(ctx.bot, q.from_user.id, text))
        await _show(q, "📢 Broadcast started. You'll get a report when it finishes.", panel_kb())

    elif act == "bcx":
        ctx.user_data.pop("bc_text", None)
        await _show(q, "Broadcast cancelled.", panel_kb())


async def _show_settings(q):
    po, so = on_off("pay_online"), on_off("show_order_id")
    await _show(q, "⚙️ <b>Settings</b>\n\n"
                   f"🌐 'Pay Online' button on QR: <b>{'ON' if po else 'OFF'}</b>\n"
                   f"🧾 Order ID shown on QR: <b>{'ON' if so else 'OFF'}</b>",
                Markup([[Btn(f"🌐 Pay Online: {'ON ✅' if po else 'OFF ⛔'}", callback_data="a:tg:pay_online")],
                        [Btn(f"🧾 Order ID on QR: {'ON ✅' if so else 'OFF ⛔'}", callback_data="a:tg:show_order_id")],
                        [Btn("⬅️ Panel", callback_data="a:home")]]))


async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    st = ctx.user_data.get("ast")
    if not st or not is_admin(update.effective_user.id):
        return False
    text = update.message.text.strip()

    if st["t"] == "padd":
        cat = st["cat"]
        parts = [x.strip() for x in text.split("|")]
        need = 4 if cat == "likes" else 3
        nums = parts[1:]
        if len(parts) != need or not parts[0] or not all(x.isdigit() for x in nums) or int(nums[0]) < 1 \
                or (cat == "likes" and int(nums[1]) < 1):
            fmt = "Name | price | days | likes per day" if cat == "likes" else "Name | price | credits"
            await update.message.reply_text(f"⚠️ Format: {fmt}  (numbers only after the name)")
            return True
        if cat == "likes":
            pid = db.add_product(parts[0][:60], int(nums[0]), int(nums[1]), int(nums[2]), "likes")
        else:
            pid = db.add_product(parts[0][:60], int(nums[0]), 1, int(nums[1]), "credits")
        ctx.user_data.pop("ast")
        prod = db.get_product(pid)
        await update.message.reply_text("✅ Product added!\n\n" + product_text(prod), parse_mode=HTML, reply_markup=product_kb(prod))

    elif st["t"] == "pedit":
        f, pid = st["f"], st["id"]
        if f == "name":
            if not text:
                return True
            val = text[:60]
        else:
            if not text.isdigit() or (f in ("price", "days") and int(text) < 1):
                await update.message.reply_text("⚠️ Send a whole number (price and days must be at least 1).")
                return True
            val = int(text)
        db.update_product(pid, f, val)
        ctx.user_data.pop("ast")
        prod = db.get_product(pid)
        await update.message.reply_text("✅ Updated!\n\n" + product_text(prod), parse_mode=HTML, reply_markup=product_kb(prod))

    elif st["t"] == "wuser":
        u = db.find_user(text)
        if not u:
            await update.message.reply_text("⚠️ User not found. They must have started the bot. Try the numeric ID or @username.")
            return True
        ctx.user_data.pop("ast")
        await update.message.reply_text(wallet_text(u), parse_mode=HTML, reply_markup=wallet_kb(u["tg_id"]))

    elif st["t"] == "wamt":
        if not text.isdigit() or int(text) < 1:
            await update.message.reply_text("⚠️ Send a whole number of rupees (at least 1).")
            return True
        amt, uid, sign = int(text), st["uid"], st["sign"]
        new = db.wallet_adjust(uid, sign * amt, "Admin added money" if sign > 0 else "Admin deducted money")
        if new is None:
            u = db.get_user(uid)
            await update.message.reply_text(f"⚠️ User only has {inr(u['balance']) if u else '₹0'}. Send a smaller amount.")
            return True
        ctx.user_data.pop("ast")
        await _send(ctx.bot, uid, (f"💰 {inr(amt)} added to your wallet by admin.\n" if sign > 0
                                   else f"➖ {inr(amt)} deducted from your wallet by admin.\n")
                    + f"New balance: {inr(new)}")
        u = db.get_user(uid)
        await update.message.reply_text(f"✅ Done.\n\n" + wallet_text(u), parse_mode=HTML, reply_markup=wallet_kb(uid))

    elif st["t"] == "bc":
        ctx.user_data.pop("ast")
        ctx.user_data["bc_text"] = text
        await update.message.reply_text(
            f"📢 <b>Preview</b>\n\n{html.escape(text)}\n\nSend to <b>{len(db.user_ids())}</b> users?",
            parse_mode=HTML,
            reply_markup=Markup([[Btn("✅ Send to all", callback_data="a:bcgo")],
                                 [Btn("❌ Cancel", callback_data="a:bcx")]]))
    return True


def register(app):
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CallbackQueryHandler(on_cb, pattern=r"^ao?:"))
