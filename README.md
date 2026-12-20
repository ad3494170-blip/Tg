# FamGateway Wallet Bot (Telegram)

Premium UPI wallet bot powered by FamGateway (famgateway.in).
Users pick an amount (Rs 1 - Rs 9999) via buttons or custom input, scan the dynamic UPI QR,
and the wallet is credited automatically within seconds of payment.

## Before you run
1. In your FamGateway dashboard, connect your FamPay Gmail (IMAP enabled + App Password)
   or activate Paytm for Business under Gateways - otherwise orders fail with a 500 error.
2. `pip install -r requirements.txt`
3. Edit `.env`: set `BOT_TOKEN` (from @BotFather) and `ADMIN_IDS` (your Telegram id).
   `FAMGATEWAY_API_KEY` is pre-filled.
4. `python bot.py`   -  test with Rs 1 first.

## How it works
- POST /api/create-order  -> QR + checkout link (order valid 5 minutes)
- Bot polls /api/verify-order.php every 4s (docs: 3-5s) and credits once (UTR also de-duplicated)
- `payable_amount` can be +Rs 0.01 when two identical orders are active; the invoice always shows
  the exact amount to pay. Wallet is credited with the base amount.

## Features
Presets + custom amount (1-9999), balance, history, shop, admin: /credit, /stats.

## Security
Your API key is also the webhook signing secret on FamGateway. Never share `.env`.
Rotate the key in the dashboard if it has been exposed.

## Shop bot (v3)
Categories: **Free Fire Likes** (days + likes/day) and **Glory Bot Credits** (one-time credits).
Withdrawals are removed. Buttons are coloured (blue / green / red) using Telegram's button styles.

Open the admin panel with `/admin` or the "Admin Panel" button on /start (IDs in `ADMIN_IDS` only).
- Products: add per category, edit name / price / days / likes-or-credits, hide, delete
- Orders: buyer pays from wallet and sends a Free Fire UID or Glory Bot account.
  Likes: tap "Day sent" each day. Credits: tap "Delivered". Cancel refunds unused days.
- User Wallet: find a user by ID or @username, add or deduct money (user is notified)
- Broadcast to all users (preview + confirm), Stats
- Settings: "Pay Online" button and "Order ID on QR" (both OFF by default)
`/cancel` stops any admin input prompt.
