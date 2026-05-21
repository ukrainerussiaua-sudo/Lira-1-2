import asyncio
from aiogram import Router, F
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from database.db import (
    get_user, use_attempt, restore_attempts, is_premium,
    save_search_settings, check_search_cooldown, update_last_search_at,
    check_batch_search_limit, use_batch_search, get_batch_search_reset_time
)
from utils.keyboards import (
    search_length_kb, filters_kb, main_menu_kb_for, search_mode_kb, must_contain_kb
)
from utils.searcher import find_free_username, find_free_usernames_batch
from config import BOT_NAME, BATCH_SEARCH_COUNT, BATCH_SEARCH_LIMIT, BATCH_SEARCH_WINDOW_HOURS

router = Router()


class SearchStates(StatesGroup):
    choosing_length = State()
    choosing_filter = State()
    choosing_must_contain = State()
    choosing_prefix = State()
    choosing_suffix = State()
    choosing_search_mode = State()
    searching = State()
    batch_choosing_length = State()
    batch_searching = State()


LENGTH_MAP = {
    "💎 5 букв (Premium)": 5,
    "🔷 6 букв": 6,
    "🔷 7 букв": 7,
}

_back_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="-"), KeyboardButton(text="◀️ Назад")]],
    resize_keyboard=True
)


# ═══════════════════════════════════════════════════════════════
# ОБЫЧНЫЙ ПОИСК (умный 1 и умный 2)
# ═══════════════════════════════════════════════════════════════

@router.message(F.text == "🔍 Найти ник")
async def start_search(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    await restore_attempts(message.from_user.id)
    prem = is_premium(user) if user else False

    if user and user.get("last_search_length"):
        await state.update_data(
            with_digits=bool(user.get("last_search_digits", 0)),
            prefix=user.get("prefix", ""),
            suffix=user.get("suffix", ""),
            must_contain="",
        )

    await state.set_state(SearchStates.choosing_length)
    await message.answer(
        "💎 <b>Выберите длину ника:</b>",
        parse_mode="HTML",
        reply_markup=search_length_kb(prem)
    )


@router.message(SearchStates.choosing_length, F.text.in_(LENGTH_MAP.keys()))
async def choose_length(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    prem = is_premium(user) if user else False
    length = LENGTH_MAP[message.text]
    if length == 5 and not prem:
        await message.answer("🔴 <b>Только для Premium!</b>", parse_mode="HTML")
        return

    data = await state.get_data()
    if data.get("with_digits") is None:
        await state.update_data(length=length, with_digits=False, prefix="", suffix="", must_contain="")
    else:
        await state.update_data(length=length)

    await _do_search(message, state)


# ─── Фильтры ──────────────────────────────────────────────────

@router.message(SearchStates.choosing_length, F.text == "🔵 Фильтры")
async def open_filters(message: Message, state: FSMContext):
    await state.set_state(SearchStates.choosing_filter)
    data = await state.get_data()
    mc = data.get("must_contain", "")
    status_extra = f"\n🔡 Обязательные символы: <code>{mc}</code>" if mc else ""
    await message.answer(
        f"🔵 <b>Настройка фильтров поиска</b>\n\n"
        f"• 🔢 С цифрами\n• 🔡 Без цифр\n• ✏️ Обязательные символы\n• 🔵 По умолчанию{status_extra}\n\n"
        f"💙 {BOT_NAME} Search",
        parse_mode="HTML",
        reply_markup=filters_kb()
    )


@router.message(SearchStates.choosing_filter, F.text.in_(["🔢 С цифрами", "🔡 Без цифр"]))
async def choose_filter(message: Message, state: FSMContext):
    with_digits = message.text == "🔢 С цифрами"
    await state.update_data(with_digits=with_digits)
    await state.set_state(SearchStates.choosing_prefix)
    await message.answer(
        "✏️ <b>Начало ника (до 3 символов)</b>\n\nОтправь <code>-</code> чтобы пропустить",
        parse_mode="HTML",
        reply_markup=_back_kb
    )


@router.message(SearchStates.choosing_filter, F.text == "✏️ Обязательные символы")
async def choose_must_contain(message: Message, state: FSMContext):
    await state.set_state(SearchStates.choosing_must_contain)
    await message.answer(
        "🔡 <b>Введите символ(ы), которые ОБЯЗАТЕЛЬНО будут в нике</b>\n\n"
        "Например: <code>x</code>, <code>kr</code>, <code>99</code>\n\n"
        "Отправь <code>-</code> чтобы пропустить",
        parse_mode="HTML",
        reply_markup=must_contain_kb()
    )


@router.message(SearchStates.choosing_must_contain)
async def save_must_contain(message: Message, state: FSMContext):
    if message.text == "◀️ Назад":
        await state.set_state(SearchStates.choosing_filter)
        user = await get_user(message.from_user.id)
        prem = is_premium(user) if user else False
        await message.answer(
            f"🔵 <b>Настройка фильтров</b>\n\n• 🔢 С цифрами\n• 🔡 Без цифр\n• ✏️ Обязательные символы",
            parse_mode="HTML", reply_markup=filters_kb()
        )
        return
    if message.text == "◀️ Главное меню":
        await state.clear()
        await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                             reply_markup=await main_menu_kb_for(message.from_user.id))
        return
    val = "" if message.text.strip() == "-" else message.text.strip().lower()
    if len(val) > 4:
        await message.answer("❌ Максимум 4 символа.")
        return
    await state.update_data(must_contain=val)
    await state.set_state(SearchStates.choosing_prefix)
    await message.answer(
        "✏️ <b>Начало ника (до 3 символов)</b>\n\nОтправь <code>-</code> чтобы пропустить",
        parse_mode="HTML",
        reply_markup=_back_kb
    )


@router.message(SearchStates.choosing_filter, F.text == "🔵 По умолчанию")
async def reset_to_default(message: Message, state: FSMContext):
    """Сбросить фильтры на значения по умолчанию."""
    await state.update_data(with_digits=False, prefix="", suffix="", must_contain="")
    user = await get_user(message.from_user.id)
    prem = is_premium(user) if user else False
    await save_search_settings(message.from_user.id, None, False, "", "")
    await state.set_state(SearchStates.choosing_length)
    await message.answer(
        "✅ <b>Фильтры сброшены на значения по умолчанию!</b>",
        parse_mode="HTML",
        reply_markup=search_length_kb(prem)
    )


@router.message(SearchStates.choosing_filter, F.text.in_(["◀️ Назад", "◀️ Главное меню"]))
async def back_from_filter(message: Message, state: FSMContext):
    if message.text == "◀️ Главное меню":
        await state.clear()
        await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                             reply_markup=await main_menu_kb_for(message.from_user.id))
        return
    user = await get_user(message.from_user.id)
    await state.set_state(SearchStates.choosing_length)
    await message.answer("💎 <b>Выберите длину ника:</b>", parse_mode="HTML",
                         reply_markup=search_length_kb(is_premium(user) if user else False))


@router.message(SearchStates.choosing_prefix)
async def choose_prefix(message: Message, state: FSMContext):
    if message.text == "◀️ Главное меню":
        await state.clear()
        await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                             reply_markup=await main_menu_kb_for(message.from_user.id))
        return
    if message.text == "◀️ Назад":
        await state.set_state(SearchStates.choosing_filter)
        await message.answer("🔵 <b>Настройка фильтров</b>", parse_mode="HTML", reply_markup=filters_kb())
        return
    prefix = "" if message.text.strip() == "-" else message.text.strip().lower()
    if len(prefix) > 3:
        await message.answer("❌ Максимум 3 символа для начала ника.")
        return
    if prefix and prefix[0].isdigit():
        await message.answer("❌ Начало ника не может быть цифрой.")
        return
    await state.update_data(prefix=prefix)
    await state.set_state(SearchStates.choosing_suffix)
    await message.answer(
        "✏️ <b>Конец ника (до 2 символов)</b>\n\nОтправь <code>-</code> чтобы пропустить",
        parse_mode="HTML",
        reply_markup=_back_kb
    )


@router.message(SearchStates.choosing_suffix)
async def choose_suffix(message: Message, state: FSMContext):
    if message.text == "◀️ Главное меню":
        await state.clear()
        await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                             reply_markup=await main_menu_kb_for(message.from_user.id))
        return
    if message.text == "◀️ Назад":
        await state.set_state(SearchStates.choosing_prefix)
        await message.answer("✏️ <b>Начало ника (до 3 символов)</b>\n\nОтправь <code>-</code> чтобы пропустить",
                             parse_mode="HTML", reply_markup=_back_kb)
        return
    suffix = "" if message.text.strip() == "-" else message.text.strip().lower()
    if len(suffix) > 2:
        await message.answer("❌ Максимум 2 символа для конца ника.")
        return
    await state.update_data(suffix=suffix)
    await state.set_state(SearchStates.choosing_search_mode)
    await message.answer(
        "🔍 <b>Выберите режим поиска:</b>\n\n"
        "🧠 <b>Умный поиск 1</b> — красивые паттерны (cvcvc), выше шанс найти красивый ник\n"
        "🔮 <b>Умный поиск 2</b> — ритмичные читаемые ники, популярные буквосочетания",
        parse_mode="HTML",
        reply_markup=search_mode_kb()
    )


@router.message(SearchStates.choosing_search_mode, F.text.in_(["🧠 Умный поиск 1", "🔮 Умный поиск 2"]))
async def choose_search_mode(message: Message, state: FSMContext):
    smart = message.text == "🧠 Умный поиск 1"
    smart2 = message.text == "🔮 Умный поиск 2"
    await state.update_data(smart_search=smart, smart2_search=smart2)
    await _do_search(message, state)


@router.message(SearchStates.choosing_search_mode, F.text == "◀️ Назад")
async def back_from_search_mode(message: Message, state: FSMContext):
    await state.set_state(SearchStates.choosing_suffix)
    await message.answer("✏️ <b>Конец ника (до 2 символов)</b>\n\nОтправь <code>-</code> чтобы пропустить",
                         parse_mode="HTML", reply_markup=_back_kb)


@router.message(SearchStates.choosing_search_mode, F.text == "◀️ Главное меню")
async def search_mode_back_to_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                         reply_markup=await main_menu_kb_for(message.from_user.id))


@router.message(SearchStates.searching)
async def search_in_progress(message: Message, state: FSMContext):
    await message.answer("⏳ Поиск уже идёт, подождите...")


@router.message(SearchStates.choosing_length, F.text == "◀️ Главное меню")
async def search_back_to_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                         reply_markup=await main_menu_kb_for(message.from_user.id))


@router.message(SearchStates.choosing_length, F.text == "🗑 Сбросить фильтры")
async def reset_filters(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    prem = is_premium(user) if user else False
    await state.update_data(with_digits=None, prefix="", suffix="", must_contain="", length=None)
    await save_search_settings(message.from_user.id, None, True, "", "")
    await message.answer(
        "✅ <b>Фильтры сброшены!</b>\n\nВыберите длину ника:",
        parse_mode="HTML",
        reply_markup=search_length_kb(prem)
    )


async def _do_search(message: Message, state: FSMContext):
    user_id = message.from_user.id

    wait = await check_search_cooldown(user_id)
    if wait > 0:
        secs = int(wait) + 1
        await message.answer(
            f"⏳ <b>Подождите {secs} сек. перед следующим поиском.</b>",
            parse_mode="HTML"
        )
        return

    user = await get_user(user_id)
    prem = is_premium(user) if user else False
    data = await state.get_data()
    length = data.get("length") or 6
    with_digits = data.get("with_digits")
    if with_digits is None:
        with_digits = False
    prefix = data.get("prefix") or ""
    suffix = data.get("suffix") or ""
    must_contain = data.get("must_contain") or ""
    smart_search = data.get("smart_search", True)
    smart2_search = data.get("smart2_search", False)

    if length == 5 and not prem:
        await message.answer("🔴 <b>5-буквенные ники — только для Premium!</b>", parse_mode="HTML")
        await state.set_state(SearchStates.choosing_length)
        return

    await save_search_settings(user_id, length, with_digits, prefix, suffix)

    if not prem:
        has_attempt = await use_attempt(user_id)
        if not has_attempt:
            await message.answer(
                "❌ <b>Попытки исчерпаны!</b>\n\n"
                "💎 Купи Premium для неограниченного поиска\n"
                "⏳ Или подожди (+6 каждые 12 часов)",
                parse_mode="HTML",
                reply_markup=await main_menu_kb_for(user_id)
            )
            await state.clear()
            return

    filter_label = "с цифрами" if with_digits else "без цифр"
    mode_label = "🧠 умный 1" if smart_search else "🔮 умный 2"
    extra = (f" | начало: <code>{prefix}</code>" if prefix else "") + \
            (f" | конец: <code>{suffix}</code>" if suffix else "") + \
            (f" | содержит: <code>{must_contain}</code>" if must_contain else "")

    await state.set_state(SearchStates.searching)
    status_msg = await message.answer(
        f"🔵 Ищу свободный ник {length} символов...\n"
        f"📋 Фильтр: {filter_label}{extra}\n"
        f"🔍 Режим: {mode_label} | Проверяю через Telegram + Fragment",
        parse_mode="HTML"
    )

    username = await find_free_username(
        length, with_digits, prefix=prefix, suffix=suffix,
        must_contain=must_contain,
        smart=smart_search, smart2=smart2_search
    )

    await update_last_search_at(user_id)
    await status_msg.delete()

    if username:
        await message.answer(
            f"💎 | {BOT_NAME} нашла @{username}\n\n"
            f"✅ Проверено: Telegram + Fragment\n"
            f"🏃 Забирай быстрее!",
            parse_mode="HTML",
            reply_markup=search_length_kb(prem)
        )
    else:
        await message.answer(
            "😔 Не удалось найти свободный ник за отведённое время. Попробуй ещё раз!",
            parse_mode="HTML",
            reply_markup=search_length_kb(prem)
        )
    await state.set_state(SearchStates.choosing_length)


# ═══════════════════════════════════════════════════════════════
# БЫСТРЫЙ ПОИСК (5 ников за раз, только premium, 5 раз в 6 часов)
# ═══════════════════════════════════════════════════════════════

_batch_length_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="⚡ 5 букв"), KeyboardButton(text="⚡ 6 букв"), KeyboardButton(text="⚡ 7 букв")],
        [KeyboardButton(text="◀️ Главное меню")],
    ],
    resize_keyboard=True
)


@router.message(F.text == "⚡ Быстрый поиск")
async def batch_search_start(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    prem = is_premium(user) if user else False

    if not prem:
        await message.answer(
            "⚡ <b>Быстрый поиск — только для Premium!</b>\n\n"
            "За один запрос выдаётся сразу <b>5 свободных ников</b>.\n"
            "Доступно <b>5 раз</b> каждые <b>6 часов</b>.\n\n"
            "💎 Купи Premium для доступа!",
            parse_mode="HTML",
            reply_markup=await main_menu_kb_for(message.from_user.id)
        )
        return

    can, remaining = await check_batch_search_limit(
        message.from_user.id, BATCH_SEARCH_LIMIT, BATCH_SEARCH_WINDOW_HOURS
    )
    if not can:
        reset_secs = await get_batch_search_reset_time(message.from_user.id, BATCH_SEARCH_WINDOW_HOURS)
        hours = reset_secs // 3600
        mins = (reset_secs % 3600) // 60
        await message.answer(
            f"⏳ <b>Лимит быстрого поиска исчерпан!</b>\n\n"
            f"Сброс через: <b>{hours}ч {mins}мин</b>\n"
            f"(5 раз каждые 6 часов)",
            parse_mode="HTML",
            reply_markup=await main_menu_kb_for(message.from_user.id)
        )
        return

    await state.set_state(SearchStates.batch_choosing_length)
    await message.answer(
        f"⚡ <b>Быстрый поиск</b>\n\n"
        f"Осталось попыток: <b>{remaining}/{BATCH_SEARCH_LIMIT}</b>\n\n"
        f"Выберите длину ников (выдам сразу {BATCH_SEARCH_COUNT} штук):",
        parse_mode="HTML",
        reply_markup=_batch_length_kb
    )


@router.message(SearchStates.batch_choosing_length,
                F.text.in_(["⚡ 5 букв", "⚡ 6 букв", "⚡ 7 букв"]))
async def batch_search_run(message: Message, state: FSMContext):
    user_id = message.from_user.id
    user = await get_user(user_id)
    prem = is_premium(user) if user else False

    if not prem:
        await state.clear()
        await message.answer("🔴 <b>Только для Premium!</b>", parse_mode="HTML",
                             reply_markup=await main_menu_kb_for(user_id))
        return

    can, remaining = await check_batch_search_limit(user_id, BATCH_SEARCH_LIMIT, BATCH_SEARCH_WINDOW_HOURS)
    if not can:
        await state.clear()
        reset_secs = await get_batch_search_reset_time(user_id, BATCH_SEARCH_WINDOW_HOURS)
        hours = reset_secs // 3600
        mins = (reset_secs % 3600) // 60
        await message.answer(
            f"⏳ <b>Лимит исчерпан!</b> Сброс через {hours}ч {mins}мин",
            parse_mode="HTML",
            reply_markup=await main_menu_kb_for(user_id)
        )
        return

    length_map = {"⚡ 5 букв": 5, "⚡ 6 букв": 6, "⚡ 7 букв": 7}
    length = length_map[message.text]

    await state.set_state(SearchStates.batch_searching)
    status_msg = await message.answer(
        f"⚡ <b>Быстрый поиск запущен!</b>\n"
        f"Ищу {BATCH_SEARCH_COUNT} свободных ников ({length} букв)...\n"
        f"⏳ Это займёт немного времени, подождите...",
        parse_mode="HTML"
    )

    results = await find_free_usernames_batch(
        count=BATCH_SEARCH_COUNT,
        length=length,
        with_digits=False,
        smart=True
    )

    await use_batch_search(user_id, BATCH_SEARCH_WINDOW_HOURS)
    can_after, remaining_after = await check_batch_search_limit(user_id, BATCH_SEARCH_LIMIT, BATCH_SEARCH_WINDOW_HOURS)

    await status_msg.delete()

    if results:
        nicks_text = "\n".join(f"💎 @{nick}" for nick in results)
        await message.answer(
            f"⚡ <b>Быстрый поиск завершён!</b>\n\n"
            f"{nicks_text}\n\n"
            f"✅ Все ники проверены: Telegram + Fragment\n"
            f"🏃 Забирай быстрее!\n\n"
            f"Осталось попыток: <b>{remaining_after}/{BATCH_SEARCH_LIMIT}</b>",
            parse_mode="HTML",
            reply_markup=_batch_length_kb
        )
    else:
        await message.answer(
            "😔 Не удалось найти свободные ники за отведённое время. Попробуй ещё раз!",
            parse_mode="HTML",
            reply_markup=_batch_length_kb
        )

    await state.set_state(SearchStates.batch_choosing_length)


@router.message(SearchStates.batch_choosing_length, F.text == "◀️ Главное меню")
async def batch_back_to_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("💎 <b>Главное меню</b>", parse_mode="HTML",
                         reply_markup=await main_menu_kb_for(message.from_user.id))


@router.message(SearchStates.batch_searching)
async def batch_in_progress(message: Message):
    await message.answer("⏳ Быстрый поиск уже идёт, подождите...")
