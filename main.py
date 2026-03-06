from __future__ import annotations

import json
import html
import logging
from pathlib import Path
from typing import Dict, List, Any
from collections import defaultdict

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# конф

START_IMAGE = Path(__file__).with_name("start_banner.png")
TELEGRAM_TOKEN = "8147457016:AAH0-R10kKJ2ERhNmwfJMidaqveypjiQePI"
DATA_PATH = Path(__file__).with_name("counters_detailed_cleaned.json")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

PENDING_MODE_KEY = "pending_mode"  # counter | counter_short | vs | explain

#база

def load_db() -> Dict[str, List[Dict[str, Any]]]:
    if not DATA_PATH.exists():
        logging.warning("База не найдена: %s", DATA_PATH)
        return {}
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        logging.error("JSON должен быть dict")
        return {}

    return {str(k).lower(): v for k, v in data.items() if isinstance(v, list)}

DB = load_db()



def norm(s: str) -> str:
    return " ".join(str(s).split()).strip().lower()

def esc(s: str) -> str:
    return html.escape(str(s), quote=False)

async def send_long(reply_func, text: str):
    limit = 3800
    cur, ln = [], 0
    parts = []
    for paragraph in text.split("\n\n"):
        add = paragraph + "\n\n"
        if ln + len(add) > limit and cur:
            parts.append("".join(cur).strip())
            cur, ln = [], 0
        cur.append(add)
        ln += len(add)
    if cur:
        parts.append("".join(cur).strip())
    for p in parts:
        await reply_func(p, parse_mode=ParseMode.HTML)

def menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📌 Контрпик героя", callback_data="m_counter"),
            InlineKeyboardButton("⚡ Коротко", callback_data="m_counter_short"),
        ],
        [InlineKeyboardButton("🧩 Контр против связки", callback_data="m_vs")],
        [InlineKeyboardButton("📚 Разбор пары", callback_data="m_explain")],
        [
            InlineKeyboardButton("📜 Список героев", callback_data="m_list"),
            InlineKeyboardButton("❌ Cancel", callback_data="m_cancel"),
        ],
    ])

def parse_enemy_list(raw: str) -> List[str]:
    raw = raw.replace(";", ",").replace("\n", ",")
    heroes = [h.strip() for h in raw.split(",") if h.strip()]
    seen, out = set(), []
    for h in heroes:
        k = norm(h)
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out

# логика

def format_counters(hero_name: str, with_reasons: bool = True) -> str:
    key = norm(hero_name)
    title = esc(hero_name.title())
    if key not in DB or not DB[key]:
        return f"😕 Не знаю контрпики для <b>{title}</b>."
    rows = DB[key]

    if not with_reasons:
        bullets = "\n".join(f"• {esc(r.get('hero',''))}" for r in rows)
        return f"🧠 Контрпики против <b>{title}</b>:\n{bullets}"

    parts = [f"🧠 Контрпики против <b>{title}</b>:"]
    for r in rows:
        hero = esc(r.get("hero", ""))
        reason = esc(r.get("reason") or "—")
        tips = r.get("tips") or []
        items = r.get("items") or []
        block = f"• <b>{hero}</b> — {reason}"
        if tips:
            block += "\n    <i>Советы:</i> " + "; ".join(esc(t) for t in tips)
        if items:
            block += "\n    <i>Предметы:</i> " + ", ".join(esc(i) for i in items)
        parts.append(block)
    return "\n\n".join(parts)

def explain_pair(hero: str, counter: str) -> str:
    key = norm(hero)
    if key not in DB or not DB[key]:
        return f"😕 Нет данных для <b>{esc(hero.title())}</b>."
    for r in DB[key]:
        if norm(r.get("hero", "")) == norm(counter):
            reason = esc(r.get("reason") or "—")
            tips = r.get("tips") or []
            items = r.get("items") or []
            lines = [
                f"📚 <b>{esc(counter.title())}</b> против <b>{esc(hero.title())}</b>",
                f"Причина: {reason}",
            ]
            if tips:
                lines.append("Советы: " + "; ".join(esc(t) for t in tips))
            if items:
                lines.append("Предметы: " + ", ".join(esc(i) for i in items))
            return "\n".join(lines)
    return f"😕 Для пары <b>{esc(hero.title())}</b> ↔ <b>{esc(counter.title())}</b> пояснение не найдено."

def format_team_counters(enemy_heroes: List[str], top_n: int = 10) -> str:
    score: Dict[str, int] = defaultdict(int)
    details: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)

    unknown: List[str] = []
    known_enemies: List[str] = []
    enemy_keys_set = {norm(x) for x in enemy_heroes}

    for enemy in enemy_heroes:
        ek = norm(enemy)
        if ek not in DB or not DB[ek]:
            unknown.append(enemy)
            continue

        known_enemies.append(enemy)

        for row in DB[ek]:
            counter_name = (row.get("hero") or "").strip()
            if not counter_name:
                continue
            ck = norm(counter_name)
            if ck in enemy_keys_set:
                continue

            score[ck] += 1
            details[ck][ek] = {
                "counter_name": counter_name,
                "enemy_name": enemy,
                "reason": row.get("reason") or "—",
                "tips": row.get("tips") or [],
                "items": row.get("items") or [],
            }

    if not known_enemies:
        return "😕 Не нашёл данных по связке (все герои неизвестны в базе)."
    if not score:
        return "😕 Не смог подобрать контрпики по этой связке."

    ranked = sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))
    enemies_title = ", ".join(f"<b>{esc(h.title())}</b>" for h in known_enemies)

    out: List[str] = [f"🧩 Контрпики против связки: {enemies_title}"]
    if unknown:
        out.append("⚠️ Нет данных для: " + ", ".join(f"<b>{esc(u.title())}</b>" for u in unknown))
    out.append(f"\n<b>Топ {min(top_n, len(ranked))}</b>:\n")

    for ck, sc in ranked[:top_n]:
        any_detail = next(iter(details[ck].values()))
        counter_display = any_detail["counter_name"].title()
        out.append(f"• <b>{esc(counter_display)}</b> — покрытие: <b>{sc}/{len(known_enemies)}</b>")
    return "\n".join(out)

# дебаг

async def log_any_update(update: Update, context: ContextTypes.DEFAULT_TYPE):

    kind = []
    if update.message: kind.append("message")
    if update.callback_query: kind.append("callback_query")
    if update.edited_message: kind.append("edited_message")
    if update.inline_query: kind.append("inline_query")
    if kind:
        logging.info("UPDATE: %s", ",".join(kind))

# клманды

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop(PENDING_MODE_KEY, None)

    text = (
        "👋 Привет! Жми кнопку — я попрошу ввод.\n\n"
        "Команды (если надо):\n"
        "• <b>/counter Pudge</b>\n"
        "• <b>/counter_short Sniper</b>\n"
        "• <b>/vs Pudge, Sniper, Lion</b>\n"
        "• <b>/explain Sniper ; Phantom Assassin</b>\n"
        "• <b>/list</b>\n"
        "• <b>/cancel</b>"
    )

    msg = update.effective_message
    if START_IMAGE.exists():
        await msg.reply_photo(
            photo=START_IMAGE.open("rb"),
            caption=text,
            parse_mode=ParseMode.HTML,
            reply_markup=menu_keyboard()
        )
    else:
        await msg.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=menu_keyboard())

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop(PENDING_MODE_KEY, None)
    await update.effective_message.reply_text("Ок, отменил.", reply_markup=menu_keyboard())

async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not DB:
        await update.effective_message.reply_text("База пуста.")
        return
    names = sorted(h.title() for h in DB.keys())
    await send_long(update.effective_message.reply_text, "📜 Герои в базе:\n" + ", ".join(esc(n) for n in names))

async def counter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text("❗ Пример: <b>/counter Pudge</b>", parse_mode=ParseMode.HTML)
        return
    hero = " ".join(context.args)
    await send_long(update.effective_message.reply_text, format_counters(hero, True))

async def counter_short_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text("❗ Пример: <b>/counter_short Sniper</b>", parse_mode=ParseMode.HTML)
        return
    hero = " ".join(context.args)
    await send_long(update.effective_message.reply_text, format_counters(hero, False))

async def vs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(context.args).strip()
    if not raw:
        await update.effective_message.reply_text("❗ Пример: <b>/vs Pudge, Sniper, Lion</b>", parse_mode=ParseMode.HTML)
        return
    enemies = parse_enemy_list(raw)
    if len(enemies) < 2:
        await update.effective_message.reply_text("❗ Нужно хотя бы 2 героя.", parse_mode=ParseMode.HTML)
        return
    await send_long(update.effective_message.reply_text, format_team_counters(enemies, 10))

async def explain_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(context.args)
    if ";" not in raw:
        await update.effective_message.reply_text("❗ Пример: <b>/explain Sniper ; Phantom Assassin</b>", parse_mode=ParseMode.HTML)
        return
    hero, counter = [p.strip() for p in raw.split(";", 1)]
    await send_long(update.effective_message.reply_text, explain_pair(hero, counter))

# кал бэк

async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    logging.info("CALLBACK OK: data=%s user=%s", q.data, q.from_user.id if q.from_user else None)

    if q.data == "m_cancel":
        context.user_data.pop(PENDING_MODE_KEY, None)
        await q.message.reply_text("Ок, отменил.", reply_markup=menu_keyboard())
        return

    if q.data == "m_list":
        await q.message.reply_text("Напиши: <b>/list</b> (или я могу вывести сам)", parse_mode=ParseMode.HTML)
        return

    if q.data == "m_counter":
        context.user_data[PENDING_MODE_KEY] = "counter"
        await q.message.reply_text("Введите название героя (пример: <b>Pudge</b>)", parse_mode=ParseMode.HTML)
        return

    if q.data == "m_counter_short":
        context.user_data[PENDING_MODE_KEY] = "counter_short"
        await q.message.reply_text("Введите название героя (пример: <b>Sniper</b>)", parse_mode=ParseMode.HTML)
        return

    if q.data == "m_vs":
        context.user_data[PENDING_MODE_KEY] = "vs"
        await q.message.reply_text(
            "Введите названия ВРАЖЕСКИХ героев через запятую.\nПример: <b>Pudge, Sniper, Lion</b>",
            parse_mode=ParseMode.HTML
        )
        return

    if q.data == "m_explain":
        context.user_data[PENDING_MODE_KEY] = "explain"
        await q.message.reply_text(
            "Введите пару: <b>Герой ; Контргерой</b>\nПример: <b>Sniper ; Phantom Assassin</b>",
            parse_mode=ParseMode.HTML
        )
        return

    await q.message.reply_text("Не понял кнопку. Нажми /start", reply_markup=menu_keyboard())

# кнопки

async def text_after_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get(PENDING_MODE_KEY)
    if not mode:
        return

    msg = update.effective_message
    user_text = (msg.text or "").strip()
    if not user_text:
        return

    context.user_data.pop(PENDING_MODE_KEY, None)

    if mode == "counter":
        await send_long(msg.reply_text, format_counters(user_text, True))
        return

    if mode == "counter_short":
        await send_long(msg.reply_text, format_counters(user_text, False))
        return

    if mode == "vs":
        enemies = parse_enemy_list(user_text)
        if len(enemies) < 2:
            await msg.reply_text("❗ Нужно хотя бы 2 героя. Пример: <b>Pudge, Sniper</b>", parse_mode=ParseMode.HTML)
            return
        await send_long(msg.reply_text, format_team_counters(enemies, 10))
        return

    if mode == "explain":
        if ";" not in user_text:
            await msg.reply_text("❗ Формат: <b>Герой ; Контргерой</b>", parse_mode=ParseMode.HTML)
            return
        hero, counter = [p.strip() for p in user_text.split(";", 1)]
        await send_long(msg.reply_text, explain_pair(hero, counter))
        return

#main

def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()


    app.add_handler(MessageHandler(filters.ALL, log_any_update), group=-1)

    # команды
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CommandHandler("counter", counter_cmd))
    app.add_handler(CommandHandler("counter_short", counter_short_cmd))
    app.add_handler(CommandHandler("vs", vs_cmd))
    app.add_handler(CommandHandler("explain", explain_cmd))
    app.add_handler(CommandHandler("list", list_cmd))


    app.add_handler(CallbackQueryHandler(menu_callback))


    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_after_button))

    logging.info("✅ Бот запущен! Ctrl+C для остановки.")

    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
