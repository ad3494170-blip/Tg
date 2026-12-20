from __future__ import annotations
import asyncio
import html
import io
import logging
import time
from datetime import datetime

from telegram import InlineKeyboardMarkup as Markup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters,
)

import config
import db
import famgateway as fg
import admin
import shop
from ui import Btn, inr, main_menu, back_menu

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("walletbot")
HTML = ParseMode.HTML


def amount_menu() -> Markup:
    rows, row = [], []
    for a in config.PRESETS:
        row.append(Btn(inr(a), callback_data=f"amt:{a}", style="success"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([Btn("✏️ Custom Amount", callback_data="custom")])
    rows.append([Btn("⬅️ Back", callback_data="home")])
    return Markup(rows)


WELCOME = (
    "🛒 <b>Free Fire Likes &amp; Glory Bot Credits Shop</b>\n\n"
    "Top up your wallet by UPI (auto-verified in seconds), then buy instantly.\n"
    f"Wallet top-up: <b>{inr(config.MIN_AMOUNT)}</b> to <b>{inr(config.MAX_AMOUNT)}</b>.\n\n"
    "👇 Choose an option below"
)


def balance_text(tg_id: int) -> str:
    return f"👛 <b>Your Balance</b>\n\n💎 <b>{inr(db.balance(tg_id))}</b>"


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    db.upsert_user(u.id, u.username)
    ctx.user_data.clear()
    await update.message.reply_text(WELCOME, parse_mode=HTML, reply_markup=main_menu(u.id))


def pay_caption(amount: int, payable, order_id: str) -> str:
    show_id = db.get_setting("show_order_id", "0") == "1"
    pay_online = db.get_setting("pay_online", "0") == "1"
    lines = ["🧾 <b>Payment Invoice</b>\n",
             f"Wallet credit: <b>{inr(amount)}</b>",
             f"💳 Pay exactly: <b>₹{payable}</b>"]
    if show_id:
        lines.append(f"Order: <code>{order_id}</code>")
    lines.append("⏳ Valid for 5 minutes\n")
    lines.append("Scan the QR with any UPI app (GPay, PhonePe, Paytm…)"
                 + (" or tap <b>Pay Online</b>." if pay_online else "."))
    lines.append("⚠️ Pay the <u>exact</u> amount shown - it is how your payment is matched. "
                 "Wallet credits automatically.")
    return "\n".join(lines)


async def create_deposit(message, tg_id: int, name: str, amount: int):
    wait = await message.reply_text("⚡ Generating your secure payment QR…")
    try:
        o = await fg.create_order(amount, f"{name} ({tg_id})")
    except Exception as e:
        log.exception("create_order failed")
        await wait.edit_text(
            f"⚠️ Could not create payment: <code>{html.escape(str(e))}</code>\nPlease try again.",
            parse_mode=HTML, reply_markup=main_menu())
        return
    order_id, payable = o["order_id"], o.get("payable_amount", amount)
    rows = []
    if db.get_setting("pay_online", "0") == "1":
        rows.append([Btn("🌐 Pay Online", url=o["checkout_url"])])
    rows.append([Btn("🔄 Check Status", callback_data=f"chk:{order_id}"), Btn("⬅️ Menu", callback_data="home")])
    kb = Markup(rows)
    caption = pay_caption(amount, payable, order_id)
    qr = await fg.fetch_qr(o["qr_url"])
    try:
        if qr:
            sent = await message.reply_photo(io.BytesIO(qr), caption=caption, parse_mode=HTML, reply_markup=kb)
        else:
            sent = await message.reply_text(caption + f"\n\nQR: {o['qr_url']}", parse_mode=HTML, reply_markup=kb)
    finally:
        try:
            await wait.delete()
        except Exception:
            pass
    db.add_deposit(order_id, tg_id, amount, str(payable), o["checkout_url"], sent.chat_id, sent.message_id)


async def settle(bot, d, st: dict) -> bool:
    """Apply a status result to a pending deposit row. Returns True if state changed."""
    if st["state"] == "paid":
        row = db.mark_deposit_paid(d["order_id"], st.get("utr"))
        if not row:
            return False
        text = (
            f"🎉 <b>Payment Received!</b>\n\n{inr(d['amount'])} added to your wallet.\n"
            f"UTR: <code>{html.escape(str(st.get('utr') or '-'))}</code>\n\n" + balance_text(d["tg_id"])
        )
        await _finish(bot, d, text)
        return True
    if st["state"] == "expired":
        db.mark_deposit(d["order_id"], "expired")
        await _finish(bot, d, f"⌛ <b>Order expired</b>\nOrder <code>{d['order_id']}</code> was not paid in time. "
                              "If you already paid, contact support with your UTR.")
        return True
    return False


async def _finish(bot, d, text: str):
    # remove the old QR message's buttons/caption, then send a fresh result message
    try:
        await bot.edit_message_caption(d["chat_id"], d["message_id"],
                                       caption="✅ Invoice closed", reply_markup=None)
    except Exception:
        try:
            await bot.edit_message_text("✅ Invoice closed", d["chat_id"], d["message_id"], reply_markup=None)
        except Exception:
            pass
    try:
        await bot.send_message(d["tg_id"], text, parse_mode=HTML, reply_markup=main_menu())
    except Exception:
        log.warning("could not message user %s", d["tg_id"])


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = q.from_user
    db.upsert_user(u.id, u.username)
    data = q.data

    if data == "home":
        ctx.user_data.clear()
        await q.message.edit_text(WELCOME, parse_mode=HTML, reply_markup=main_menu(u.id))

    elif data == "add":
        ctx.user_data.clear()
        await q.message.edit_text(
            f"➕ <b>Add Money</b>\n\nSelect an amount ({inr(config.MIN_AMOUNT)} - {inr(config.MAX_AMOUNT)}):",
            parse_mode=HTML, reply_markup=amount_menu())

    elif data == "custom":
        ctx.user_data["await_amount"] = True
        await q.message.edit_text(
            f"✏️ Send the amount as a whole number between <b>{config.MIN_AMOUNT}</b> and <b>{config.MAX_AMOUNT}</b>.",
            parse_mode=HTML, reply_markup=Markup([[Btn("⬅️ Back", callback_data="add")]]))

    elif data.startswith("amt:"):
        amount = int(data.split(":")[1])
        if config.MIN_AMOUNT <= amount <= config.MAX_AMOUNT:
            await create_deposit(q.message, u.id, u.first_name or "User", amount)

    elif data.startswith("chk:"):
        d = db.get_deposit(data.split(":", 1)[1])
        if not d or d["tg_id"] != u.id:
            return
        if d["status"] != "pending":
            await q.answer(f"Order is {d['status']}.", show_alert=True)
            return
        st = await fg.get_status(d["order_id"])
        if not await settle(ctx.bot, d, st):
            await q.answer("⏳ Payment not received yet. Complete the UPI payment and try again.", show_alert=True)

    elif data == "bal":
        await q.message.edit_text(balance_text(u.id), parse_mode=HTML, reply_markup=back_menu())

    elif data == "hist":
        rows = db.history(u.id)
        if not rows:
            text = "📜 <b>History</b>\n\nNo transactions yet."
        else:
            lines = []
            for r in rows:
                sign = "🟢 +" if r["delta"] > 0 else "🔴 -"
                t = datetime.fromtimestamp(r["created"]).strftime("%d %b %H:%M")
                lines.append(f"{sign}{inr(abs(r['delta']))} · {html.escape(r['note'])} · <i>{t}</i>")
            text = "📜 <b>Last transactions</b>\n\n" + "\n".join(lines)
        await q.message.edit_text(text, parse_mode=HTML, reply_markup=back_menu())

    elif data == "help":
        await q.message.edit_text(
            "❓ <b>Help</b>\n\n"
            "• <b>Add Money</b> - pick an amount, pay by UPI QR, wallet credits automatically.\n"
            "• Always pay the <b>exact</b> amount shown on the invoice.\n"
            "• <b>Shop</b> - buy Free Fire Likes or Glory Bot Credits from your wallet.\n"
            "• <b>My Orders</b> - track your orders.\n"
            "• /balance · /history", parse_mode=HTML, reply_markup=back_menu())


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=main_menu(update.effective_user.id))


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await admin.handle_text(update, ctx) or await shop.handle_text(update, ctx):
        return
    if not ctx.user_data.get("await_amount"):
        await update.message.reply_text("Use the menu 👇", reply_markup=main_menu())
        return
    txt = update.message.text.strip().replace("₹", "").replace(",", "")
    if not txt.isdigit() or not config.MIN_AMOUNT <= int(txt) <= config.MAX_AMOUNT:
        await update.message.reply_text(
            f"⚠️ Enter a whole number between {config.MIN_AMOUNT} and {config.MAX_AMOUNT}.")
        return
    ctx.user_data.clear()
    u = update.effective_user
    db.upsert_user(u.id, u.username)
    await create_deposit(update.message, u.id, u.first_name or "User", int(txt))


async def cmd_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    db.upsert_user(update.effective_user.id, update.effective_user.username)
    await update.message.reply_text(balance_text(update.effective_user.id), parse_mode=HTML, reply_markup=main_menu())


async def cmd_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = db.history(update.effective_user.id)
    if not rows:
        await update.message.reply_text("No transactions yet.")
        return
    lines = [f"{'+' if r['delta'] > 0 else '-'}{inr(abs(r['delta']))} · {html.escape(r['note'])}" for r in rows]
    await update.message.reply_text("📜 <b>Last transactions</b>\n\n" + "\n".join(lines), parse_mode=HTML)


def admin_only(fn):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id in config.ADMIN_IDS:
            await fn(update, ctx)
    return wrapper


@admin_only
async def cmd_credit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        uid, amt = int(ctx.args[0]), int(ctx.args[1])
    except Exception:
        await update.message.reply_text("Usage: /credit <user_id> <amount> (negative to debit)")
        return
    db.admin_credit(uid, amt, "Admin adjustment")
    await update.message.reply_text(f"Done. New balance: {inr(db.balance(uid))}")


@admin_only
async def cmd_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    users, held, deposited, _ = db.stats()
    await update.message.reply_text(
        f"📊 Users: {users}\nWallet liabilities: {inr(held)}\nTotal deposited: {inr(deposited)}")


async def poll_deposits(ctx: ContextTypes.DEFAULT_TYPE):
    """Every few seconds: auto-credit paid orders, close expired ones."""
    for d in db.pending_deposits():
        try:
            st = await fg.get_status(d["order_id"])
            if st["state"] == "pending" and time.time() - d["created"] > config.ORDER_TTL:
                st = {"state": "expired"}
            await settle(ctx.bot, d, st)
        except Exception:
            log.exception("poll error for %s", d["order_id"])


class _Ctx:
    def __init__(self, bot):
        self.bot = bot


async def poll_loop(app):
    ctx = _Ctx(app.bot)
    await asyncio.sleep(5)
    while True:
        try:
            await poll_deposits(ctx)
        except Exception:
            log.exception("poll loop error")
        await asyncio.sleep(config.POLL_INTERVAL)


async def post_init(app):
    app.create_task(poll_loop(app))


def main():
    if not config.BOT_TOKEN or "PASTE" in config.BOT_TOKEN:
        raise SystemExit("Set BOT_TOKEN in .env (get it from @BotFather)")
    if not config.FAMGATEWAY_API_KEY:
        raise SystemExit("Set FAMGATEWAY_API_KEY in .env")
    db.init_all()
    app = Application.builder().token(config.BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("balance", cmd_balance))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("credit", cmd_credit))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    admin.register(app)
    shop.register(app)
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
