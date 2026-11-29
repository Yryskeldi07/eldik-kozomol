import asyncio
import os
import re
import html
from typing import Any

import httpx
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

# ============================================================
# CONFIGURATION
# ============================================================

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN", "").strip()
API = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN не найден. Проверьте переменную окружения BOT_TOKEN.")


# ============================================================
# TEXTS
# ============================================================

BRAND = "<b>ЭЛДИК КӨЗӨМӨЛ</b>"

LEGAL_WARNING = (
    "<b>⚖️ ПРАВОВОЕ ПРЕДУПРЕЖДЕНИЕ</b>\n\n"
    "За заведомо ложные сообщения и показания в случаях, предусмотренных "
    "законодательством Кыргызской Республики, может наступать ответственность. "
    "При этом закон предусматривает гарантии и исключения, включая право не "
    "свидетельствовать против себя и близких родственников.\n\n"
    "Сообщайте только известные вам факты. Отделяйте то, что вы лично видели, "
    "от предположений. Не создавайте доказательства и не обвиняйте людей без оснований.\n\n"
    "Это информационное предупреждение, а не юридическая консультация."
)

DISCLAIMER = (
    "<b>О проекте</b>\n\n"
    "«Элдик Көзөмөл» — независимый технический канал для направления сообщений "
    "о предполагаемых правонарушениях. Он не является официальной государственной "
    "приёмной и не гарантирует передачу сообщения государственному органу.\n\n"
    "<b>Важно об анонимности:</b> Telegram не гарантирует полной анонимности. "
    "Не указывайте имя, телефон, адрес и другие персональные данные, если не хотите "
    "их раскрывать. Не отправляйте пароли и коды подтверждения.\n\n"
    "Если человеку прямо сейчас угрожает опасность, обратитесь в экстренные службы."
)

TEXT: dict[str, dict[str, str]] = {
    "ru": {
        "welcome": "<b>ЭЛДИК КӨЗӨМӨЛ</b>\nОбщественный контроль и канал сообщений\n\nВыберите действие в меню ниже.",
        "choose_language": "🌐 <b>Выберите язык / Тилди тандаңыз</b>",
        "menu": "<b>Главное меню</b>\nВыберите нужный раздел:",
        "new_report": "📝 Подать обращение",
        "status": "🔎 Проверить статус",
        "about": "🛡️ О проекте и безопасности",
        "language": "🌐 Сменить язык",
        "home": "🏠 Главное меню",
        "cancel": "✖️ Отменить",
        "choose_category": "🗂 <b>Шаг 1 из 4. Категория</b>\nВыберите тему обращения:",
        "region": "📍 <b>Шаг 2 из 4. Регион</b>\nВыберите область или город республиканского значения Кыргызстана:",
        "district": "📍 <b>Шаг 3 из 4. Район</b>\nУкажите район или нажмите «Пропустить».",
        "skip": "Пропустить",
        "description": "📝 <b>Шаг 4 из 4. Описание</b>\n\nОпишите, что произошло. Минимум 30 символов. Укажите известные факты, даты и обстоятельства. Не добавляйте предположения как доказанные факты.",
        "preview": "📋 <b>Проверьте обращение перед отправкой</b>\n\n<b>Категория:</b> {category}\n<b>Регион:</b> {region}\n<b>Район:</b> {district}\n\n<b>Описание:</b>\n{description}\n\nПосле подтверждения обращение будет передано на сервер.",
        "confirm_send": "✅ Отправить обращение",
        "edit_text": "✏️ Изменить описание",
        "submit_cancelled": "Отправка отменена. Вы можете начать заново из главного меню.",
        "invalid_text": "Отправьте текстовое сообщение. Для отмены используйте /cancel.",
        "status_created": "📅 <b>Дата регистрации:</b> {date}",
        "status_updated": "🕒 <b>Последнее обновление:</b> {date}",
        "final_response_date": "📅 <b>Дата итогового ответа:</b> {date}",
        "public_updates": "<b>Ход рассмотрения:</b>\n{updates}",
        "final_response": "📨 <b>Ответ по обращению:</b>\n{answer}",
        "no_updates": "Пока нет опубликованных обновлений по обращению.",
        "department": "<b>Ответственный орган:</b> {department}",
        "too_short": "Пожалуйста, добавьте подробности. Минимальная длина описания — 30 символов.",
        "sending": "⏳ Отправляем обращение на сервер…",
        "connection_error": "Не удалось подключиться к серверу. Попробуйте позже. Обращение не подтверждено как зарегистрированное.",
        "server_error": "Сервер не принял обращение. Попробуйте позже. Обращение не подтверждено как зарегистрированное.",
        "bad_response": "Сервер вернул некорректный ответ. Не удалось подтвердить регистрацию обращения.",
        "registered": "✅ <b>Обращение зарегистрировано</b>\n\n<b>Номер:</b> <code>{code}</code>\n\nЕсли у вас есть доказательства, прикрепите фотографии, видео или документы — отправляйте их по одному. Если материалов нет или вы не хотите их отправлять, нажмите «Пропустить».\n\nСохраните номер — он понадобится для проверки статуса.",
        "file_added": "📎 Файл <b>{name}</b> прикреплён к обращению <code>{code}</code>.",
        "file_help": "📎 <b>Материалы и доказательства (необязательно)</b>\n\nПри наличии отправьте фото, видео или документ. Можно отправлять несколько файлов по одному.\nПоддерживаются JPG, PNG, WEBP, PDF, DOC, DOCX, MP4 и WEBM.\n\nЕсли доказательств нет — нажмите «Пропустить».",
        "file_type": "Этот формат не поддерживается. Разрешены JPG, PNG, WEBP, PDF, DOC, DOCX, MP4 и WEBM.",
        "file_error": "Не удалось загрузить файл. Проверьте формат и размер, затем попробуйте ещё раз.",
        "file_server_error": "Сервер отклонил файл: {detail}",
        "done": "✅ <b>Приём файлов завершён</b>\n\nНомер обращения: <code>{code}</code>\nСохраните его для проверки статуса.",
        "ask_code": "Введите номер обращения в формате <code>EK-XXXXXXXXXX</code>.",
        "bad_code": "Неверный формат. Введите номер, начинающийся с <code>EK-</code>.",
        "not_found": "Обращение с таким номером не найдено. Проверьте номер и попробуйте ещё раз.",
        "status_result": "🔎 <b>Информация об обращении</b>\n\n<b>Номер:</b> <code>{code}</code>\n<b>Статус:</b> {status}",
        "service_error": "Сервис временно недоступен. Попробуйте позже.",
        "cancelled": "Действие отменено. Вы вернулись в главное меню.",
        "choose_button": "Пожалуйста, воспользуйтесь кнопками меню.",
        "finish": "Пропустить / Завершить",
        "status_names": {"new": "Новое", "review": "На рассмотрении", "referred": "Направлено", "need_info": "Требуется информация", "closed": "Закрыто"},
        "categories": [
            ("Коррупция", "corruption"), ("Преступление", "crime"),
            ("Злоупотребление", "abuse"), ("Киберпреступление", "cybercrime"),
            ("Киберсталкинг", "cyberstalking"), ("Буллинг", "bullying"),
            ("Семейное насилие", "domestic_violence"), ("Мошенничество", "fraud"),
            ("Кража", "theft"), ("Наркопреступление", "drug_crime"),
            ("Изнасилование", "rape"), ("Грабёж и разбой", "robbery"),
            ("Вымогательство", "extortion"), ("Убийство", "murder"),
            ("Другое", "other"),
        ],
    },
    "ky": {
        "welcome": "<b>ЭЛДИК КӨЗӨМӨЛ</b>\nКоомдук көзөмөл жана билдирүү каналы\n\nТөмөнкү менюдан керектүү бөлүмдү тандаңыз.",
        "choose_language": "🌐 <b>Выберите язык / Тилди тандаңыз</b>",
        "menu": "<b>Башкы меню</b>\nКеректүү бөлүмдү тандаңыз:",
        "new_report": "📝 Кайрылуу жөнөтүү",
        "status": "🔎 Кайрылуунун статусу",
        "about": "🛡️ Долбоор жана коопсуздук",
        "language": "🌐 Тилди өзгөртүү",
        "home": "🏠 Башкы меню",
        "cancel": "✖️ Жокко чыгаруу",
        "choose_category": "🗂 <b>1/4-кадам. Категория</b>\nКайрылуунун темасын тандаңыз:",
        "region": "📍 <b>2/4-кадам. Аймак</b>\nКыргызстандын облусун же республикалык маанидеги шаарын тандаңыз:",
        "district": "📍 <b>3/4-кадам. Район</b>\nРайонду көрсөтүңүз же «Өткөрүп жиберүү» баскычын басыңыз.",
        "skip": "Өткөрүп жиберүү",
        "description": "📝 <b>4/4-кадам. Окуянын сүрөттөлүшү</b>\n\nОкуяны толук сүрөттөп бериңиз. Кеминде 30 белги. Белгилүү фактыларды, даталарды жана жагдайларды көрсөтүңүз.",
        "preview": "📋 <b>Жөнөтүүдөн мурун кайрылууну текшериңиз</b>\n\n<b>Категория:</b> {category}\n<b>Облус:</b> {region}\n<b>Район:</b> {district}\n\n<b>Сүрөттөмө:</b>\n{description}\n\nЫрастагандан кийин кайрылуу серверге жөнөтүлөт.",
        "confirm_send": "✅ Кайрылууну жөнөтүү",
        "edit_text": "✏️ Сүрөттөмөнү өзгөртүү",
        "submit_cancelled": "Жөнөтүү токтотулду. Башкы менюдан кайра баштасаңыз болот.",
        "invalid_text": "Текст түрүндө билдирүү жөнөтүңүз. Жокко чыгаруу үчүн /cancel басыңыз.",
        "status_created": "📅 <b>Катталган күнү:</b> {date}",
        "status_updated": "🕒 <b>Акыркы жаңыртуу:</b> {date}",
        "final_response_date": "📅 <b>Акыркы жооп берилген күн:</b> {date}",
        "public_updates": "<b>Каралуунун жүрүшү:</b>\n{updates}",
        "final_response": "📨 <b>Кайрылуу боюнча жооп:</b>\n{answer}",
        "no_updates": "Азырынча кайрылуу боюнча жарыяланган жаңыртуулар жок.",
        "department": "<b>Жооптуу орган:</b> {department}",
        "too_short": "Көбүрөөк маалымат бериңиз. Сүрөттөмө кеминде 30 белгиден турушу керек.",
        "sending": "⏳ Кайрылуу серверге жөнөтүлүүдө…",
        "connection_error": "Серверге туташуу мүмкүн болгон жок. Кийинчерээк аракет кылыңыз. Кайрылуунун катталганы ырасталган жок.",
        "server_error": "Сервер кайрылууну кабыл алган жок. Кийинчерээк аракет кылыңыз.",
        "bad_response": "Сервер туура эмес жооп берди. Кайрылуунун катталганы ырасталган жок.",
        "registered": "✅ <b>Кайрылуу катталды</b>\n\n<b>Номери:</b> <code>{code}</code>\n\nДалилдериңиз болсо, сүрөттөрдү, видеолорду же документтерди бирден жөнөтүңүз. Эгер материал жок болсо же жөнөткүңүз келбесе, «Өткөрүп жиберүү» баскычын басыңыз.\n\nНомерди сактап коюңуз — статусун текшерүү үчүн керек болот.",
        "file_added": "📎 <b>{name}</b> файлы <code>{code}</code> кайрылуусуна тиркелди.",
        "file_help": "📎 <b>Материалдар жана далилдер (милдеттүү эмес)</b>\n\nМүмкүн болсо сүрөт, видео же документ жөнөтүңүз. Бир нече файлды бирден жөнөтсөңүз болот.\nJPG, PNG, WEBP, PDF, DOC, DOCX, MP4 жана WEBM форматтары колдоого алынат.\n\nДалил жок болсо — «Өткөрүп жиберүү» баскычын басыңыз.",
        "file_type": "Бул формат колдоого алынбайт. JPG, PNG, WEBP, PDF, DOC, DOCX, MP4 жана WEBM жөнөтүңүз.",
        "file_error": "Файл жүктөлгөн жок. Форматын жана өлчөмүн текшерип, кайра аракет кылыңыз.",
        "file_server_error": "Сервер файлды кабыл алган жок: {detail}",
        "done": "✅ <b>Файлдарды кабыл алуу аяктады</b>\n\nКайрылуунун номери: <code>{code}</code>\nСтатусту текшерүү үчүн номерди сактаңыз.",
        "ask_code": "Кайрылуунун номерин <code>EK-XXXXXXXXXX</code> форматында киргизиңиз.",
        "bad_code": "Номер туура эмес. <code>EK-</code> менен башталган номерди киргизиңиз.",
        "not_found": "Мындай номердеги кайрылуу табылган жок. Номерди текшериңиз.",
        "status_result": "🔎 <b>Кайрылуу жөнүндө маалымат</b>\n\n<b>Номери:</b> <code>{code}</code>\n<b>Статусу:</b> {status}",
        "service_error": "Кызмат убактылуу жеткиликсиз. Кийинчерээк аракет кылыңыз.",
        "cancelled": "Аракет жокко чыгарылды. Башкы менюга кайттыңыз.",
        "choose_button": "Сураныч, менюдагы баскычтарды колдонуңуз.",
        "finish": "Өткөрүп жиберүү / Аяктоо",
        "status_names": {"new": "Жаңы", "review": "Каралууда", "referred": "Жөнөтүлдү", "need_info": "Кошумча маалымат керек", "closed": "Жабылды"},
        "categories": [
            ("Коррупция", "corruption"), ("Кылмыш", "crime"),
            ("Кызмат абалынан кыянаттык", "abuse"), ("Киберкылмыштуулук", "cybercrime"),
            ("Киберкуугунтук", "cyberstalking"), ("Буллинг", "bullying"),
            ("Үй-бүлөлүк зомбулук", "domestic_violence"), ("Алдамчылык", "fraud"),
            ("Уурулук", "theft"), ("Баңгизатка байланыштуу кылмыш", "drug_crime"),
            ("Зордуктоо", "rape"), ("Каракчылык жана тоноо", "robbery"),
            ("Опузалап талап кылуу", "extortion"), ("Адам өлтүрүү", "murder"),
            ("Башка", "other"),
        ],
    },
}


# ============================================================
# FSM STATES
# ============================================================

class Form(StatesGroup):
    language = State()
    category = State()
    region = State()
    district = State()
    description = State()
    confirmation = State()
    attachments = State()
    status_code = State()


def get_lang(data: dict[str, Any]) -> str:
    return data.get("language", "ru") if data.get("language") in TEXT else "ru"


def tr(lang: str, key: str) -> str:
    return TEXT[get_lang({"language": lang})][key]


# ============================================================
# INLINE KEYBOARDS — NO LARGE REPLY KEYBOARD
# ============================================================

def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇰🇬 Кыргызча", callback_data="lang:ky")],
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru")],
    ])


def main_menu_keyboard(lang: str) -> InlineKeyboardMarkup:
    t = TEXT[lang]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t["new_report"], callback_data="menu:new")],
        [InlineKeyboardButton(text=t["status"], callback_data="menu:status")],
        [InlineKeyboardButton(text=t["about"], callback_data="menu:about")],
        [InlineKeyboardButton(text=t["language"], callback_data="menu:language")],
    ])


def category_keyboard(lang: str) -> InlineKeyboardMarkup:
    rows = []
    for label, value in TEXT[lang]["categories"]:
        rows.append([InlineKeyboardButton(text=label, callback_data=f"category:{value}")])
    rows.append([InlineKeyboardButton(text=TEXT[lang]["cancel"], callback_data="form:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# Административные регионы Кыргызской Республики.
# Включены 7 областей и 2 города республиканского значения.
REGIONS = {
    "batken": {"ru": "Баткенская область", "ky": "Баткен облусу"},
    "jalal_abad": {"ru": "Джалал-Абадская область", "ky": "Жалал-Абад облусу"},
    "issyk_kul": {"ru": "Иссык-Кульская область", "ky": "Ысык-Көл облусу"},
    "naryn": {"ru": "Нарынская область", "ky": "Нарын облусу"},
    "osh_region": {"ru": "Ошская область", "ky": "Ош облусу"},
    "talas": {"ru": "Таласская область", "ky": "Талас облусу"},
    "chuy": {"ru": "Чуйская область", "ky": "Чүй облусу"},
    "bishkek": {"ru": "г. Бишкек", "ky": "Бишкек шаары"},
    "osh_city": {"ru": "г. Ош", "ky": "Ош шаары"},
}


def region_keyboard(lang: str) -> InlineKeyboardMarkup:
    rows = []
    # По две кнопки в строке, чтобы список был компактным на телефоне.
    buttons = [
        InlineKeyboardButton(text=names[lang], callback_data=f"region:{key}")
        for key, names in REGIONS.items()
    ]
    for i in range(0, len(buttons), 2):
        rows.append(buttons[i:i + 2])
    rows.append([InlineKeyboardButton(text=TEXT[lang]["skip"], callback_data="skip:region")])
    rows.append([InlineKeyboardButton(text=TEXT[lang]["cancel"], callback_data="form:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def skip_keyboard(lang: str, stage: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXT[lang]["skip"], callback_data=f"skip:{stage}")],
        [InlineKeyboardButton(text=TEXT[lang]["cancel"], callback_data="form:cancel")],
    ])


def attachment_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXT[lang]["finish"], callback_data="attachments:done")],
        [InlineKeyboardButton(text=TEXT[lang]["cancel"], callback_data="form:cancel")],
    ])


def confirmation_keyboard(lang: str) -> InlineKeyboardMarkup:
    t = TEXT[lang]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t["confirm_send"], callback_data="report:submit")],
        [InlineKeyboardButton(text=t["edit_text"], callback_data="report:edit")],
        [InlineKeyboardButton(text=t["cancel"], callback_data="form:cancel")],
    ])


def back_menu_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=TEXT[lang]["home"], callback_data="menu:home")]
    ])


# ============================================================
# START / WARNING / LANGUAGE / MENU
# ============================================================

async def start(message: Message, state: FSMContext):
    await state.clear()
    buttons = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Понимаю, продолжить / Түшүндүм, улантуу", callback_data="warning:accept")],
        [InlineKeyboardButton(text="Отказаться / Баш тартуу", callback_data="warning:decline")],
    ])
    await message.answer(LEGAL_WARNING, reply_markup=buttons)


async def warning_accept(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(DISCLAIMER)
    await callback.message.answer(TEXT["ru"]["choose_language"], reply_markup=language_keyboard())
    await state.set_state(Form.language)


async def warning_decline(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.edit_text("Вы отказались продолжить. Чтобы начать заново, отправьте /start.")


async def choose_language(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    lang = callback.data.split(":", 1)[1]
    await state.update_data(language=lang)
    await state.set_state(None)
    await callback.message.edit_text(TEXT[lang]["welcome"], reply_markup=main_menu_keyboard(lang))


async def show_menu(message: Message, state: FSMContext):
    data = await state.get_data()
    lang = get_lang(data)
    await state.set_state(None)
    await message.answer(TEXT[lang]["menu"], reply_markup=main_menu_keyboard(lang))


async def menu_action(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    action = callback.data.split(":", 1)[1]
    data = await state.get_data()
    lang = get_lang(data)
    t = TEXT[lang]

    if action == "home":
        await state.set_state(None)
        await callback.message.edit_text(t["menu"], reply_markup=main_menu_keyboard(lang))
    elif action == "language":
        await state.set_state(Form.language)
        await callback.message.edit_text(t["choose_language"], reply_markup=language_keyboard())
    elif action == "about":
        await callback.message.edit_text(DISCLAIMER, reply_markup=back_menu_keyboard(lang))
    elif action == "new":
        await state.update_data(category=None, region=None, district=None)
        await state.set_state(Form.category)
        await callback.message.edit_text(t["choose_category"], reply_markup=category_keyboard(lang))
    elif action == "status":
        await state.set_state(Form.status_code)
        await callback.message.answer(t["ask_code"], reply_markup=back_menu_keyboard(lang))


# ============================================================
# REPORT FORM
# ============================================================

async def category_selected(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    category_value = callback.data.split(":", 1)[1]
    data = await state.get_data()
    lang = get_lang(data)
    allowed = {value for _, value in TEXT[lang]["categories"]}
    if category_value not in allowed:
        await callback.message.answer(TEXT[lang]["choose_button"])
        return
    await state.update_data(category=category_value)
    await state.set_state(Form.region)
    await callback.message.edit_text(TEXT[lang]["region"], reply_markup=region_keyboard(lang))


async def region_selected(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    region_key = callback.data.split(":", 1)[1]
    data = await state.get_data()
    lang = get_lang(data)
    if region_key not in REGIONS:
        await callback.answer(TEXT[lang]["choose_button"], show_alert=True)
        return
    selected_region = REGIONS[region_key][lang]
    await state.update_data(region=selected_region)
    await state.set_state(Form.district)
    await callback.message.edit_text(
        f"{html.escape(selected_region)}\n\n{TEXT[lang]['district']}",
        reply_markup=skip_keyboard(lang, "district"),
    )


async def skip_location(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    stage = callback.data.split(":", 1)[1]
    data = await state.get_data()
    lang = get_lang(data)
    if stage == "region" and await state.get_state() == Form.region.state:
        await state.update_data(region=None)
        await state.set_state(Form.district)
        await callback.message.edit_text(TEXT[lang]["district"], reply_markup=skip_keyboard(lang, "district"))
    elif stage == "district" and await state.get_state() == Form.district.state:
        await state.update_data(district=None)
        await state.set_state(Form.description)
        await callback.message.edit_text(TEXT[lang]["description"], reply_markup=back_menu_keyboard(lang))
    else:
        await callback.answer(TEXT[lang]["choose_button"], show_alert=False)



async def district(message: Message, state: FSMContext):
    data = await state.get_data()
    lang = get_lang(data)
    value = (message.text or "").strip()
    if not value:
        await message.answer(TEXT[lang]["district"], reply_markup=skip_keyboard(lang, "district"))
        return
    if value.lower() in {"пропустить", "өткөрүп жиберүү"}:
        value = ""
    await state.update_data(district=value[:100] or None)
    await state.set_state(Form.description)
    await message.answer(TEXT[lang]["description"], reply_markup=back_menu_keyboard(lang))


async def description(message: Message, state: FSMContext):
    data = await state.get_data()
    lang = get_lang(data)
    text = (message.text or "").strip()
    if len(text) < 30:
        await message.answer(TEXT[lang]["too_short"])
        return
    if len(text) > 10000:
        text = text[:10000]

    await state.update_data(description=text)
    await state.set_state(Form.confirmation)

    category_map = dict(TEXT[lang]["categories"])
    preview = TEXT[lang]["preview"].format(
        category=html.escape(category_map.get(data.get("category"), "—")),
        region=html.escape(data.get("region") or "—"),
        district=html.escape(data.get("district") or "—"),
        description=html.escape(text),
    )
    await message.answer(preview, reply_markup=confirmation_keyboard(lang))


async def submit_report(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    lang = get_lang(data)
    payload = {
        "language": lang,
        "category": data.get("category"),
        "region": data.get("region"),
        "district": data.get("district"),
        "description": data.get("description"),
    }

    progress = await callback.message.answer(TEXT[lang]["sending"])
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=8.0)) as client:
            response = await client.post(f"{API}/api/v1/reports", json=payload)
            response.raise_for_status()
            result = response.json()
    except httpx.RequestError:
        await progress.edit_text(TEXT[lang]["connection_error"])
        await state.set_state(None)
        return
    except httpx.HTTPStatusError:
        await progress.edit_text(TEXT[lang]["server_error"])
        await state.set_state(None)
        return
    except (ValueError, TypeError):
        await progress.edit_text(TEXT[lang]["bad_response"])
        await state.set_state(None)
        return

    public_code = result.get("public_code")
    upload_token = result.get("upload_token")
    if not isinstance(public_code, str) or not re.fullmatch(r"EK-[A-Z0-9]{6,20}", public_code):
        await progress.edit_text(TEXT[lang]["bad_response"])
        await state.set_state(None)
        return
    if not isinstance(upload_token, str) or not upload_token:
        await progress.edit_text(TEXT[lang]["bad_response"])
        await state.set_state(None)
        return

    await state.update_data(public_code=public_code, upload_token=upload_token, attachment_count=0)
    await state.set_state(Form.attachments)
    await progress.edit_text(TEXT[lang]["registered"].format(code=html.escape(public_code)))
    await callback.message.answer(TEXT[lang]["file_help"], reply_markup=attachment_keyboard(lang))


async def edit_report_description(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    lang = get_lang(data)
    await state.set_state(Form.description)
    await callback.message.answer(TEXT[lang]["description"], reply_markup=back_menu_keyboard(lang))


# ============================================================
# ATTACHMENTS
# ============================================================

async def upload_attachment(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    lang = get_lang(data)
    public_code = data.get("public_code")
    upload_token = data.get("upload_token")

    if not public_code or not upload_token:
        await message.answer(TEXT[lang]["file_error"])
        await state.clear()
        return

    file_id = None
    filename = None
    content_type = None

    file_size = None
    if message.photo:
        photo = message.photo[-1]
        file_size = photo.file_size
        file_id = photo.file_id
        filename = f"telegram_photo_{photo.file_unique_id}.jpg"
        content_type = "image/jpeg"
    elif message.document:
        doc = message.document
        file_id = doc.file_id
        file_size = doc.file_size
        filename = doc.file_name or f"telegram_document_{doc.file_unique_id}"
        content_type = (doc.mime_type or "application/octet-stream").lower().split(";", 1)[0].strip()
    elif message.video:
        video = message.video
        file_id = video.file_id
        file_size = video.file_size
        filename = video.file_name or f"telegram_video_{video.file_unique_id}.mp4"
        content_type = "video/mp4"
    else:
        await message.answer(TEXT[lang]["file_help"], reply_markup=attachment_keyboard(lang))
        return

    # Telegram cloud Bot API обычно позволяет скачать файл ботом размером до 20 МБ.
    if file_size and file_size > 20 * 1024 * 1024:
        size_warning = (
            "Файл больше 20 МБ. Отправьте файл меньшего размера."
            if lang == "ru"
            else "Файл 20 МБдан чоң. Көлөмү азыраак файл жөнөтүңүз."
        )
        await message.answer(size_warning, reply_markup=attachment_keyboard(lang))
        return

    allowed = {
        "image/jpeg", "image/png", "image/webp",
        "application/pdf", "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "video/mp4", "video/webm",
    }
    if content_type not in allowed:
        await message.answer(TEXT[lang]["file_type"], reply_markup=attachment_keyboard(lang))
        return

    try:
        telegram_file = await bot.get_file(file_id)
        downloaded = await bot.download_file(telegram_file.file_path)
        file_bytes = downloaded.getvalue() if hasattr(downloaded, "getvalue") else downloaded.read()
        if not file_bytes:
            raise ValueError("empty file")

        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(
                f"{API}/api/v1/reports/{public_code}/attachments",
                params={"upload_token": upload_token},
                files={"file": (filename, file_bytes, content_type)},
            )
            response.raise_for_status()

        count = int(data.get("attachment_count", 0)) + 1
        await state.update_data(attachment_count=count)
        await message.answer(
            TEXT[lang]["file_added"].format(name=html.escape(filename), code=html.escape(public_code)),
            reply_markup=attachment_keyboard(lang),
        )
    except httpx.HTTPStatusError as exc:
        detail = "Сервер отклонил файл."
        try:
            body = exc.response.json()
            detail = body.get("detail", detail)
        except Exception:
            pass
        await message.answer(TEXT[lang]["file_server_error"].format(detail=html.escape(str(detail))), reply_markup=attachment_keyboard(lang))
    except Exception:
        await message.answer(TEXT[lang]["file_error"], reply_markup=attachment_keyboard(lang))


async def finish_attachments(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    lang = get_lang(data)
    code = data.get("public_code")
    await state.clear()
    await callback.message.edit_text(
        TEXT[lang]["done"].format(code=code or "—"),
        reply_markup=main_menu_keyboard(lang),
    )


async def finish_attachments_command(message: Message, state: FSMContext):
    data = await state.get_data()
    lang = get_lang(data)
    code = data.get("public_code")
    await state.clear()
    await message.answer(
        TEXT[lang]["done"].format(code=code or "—"),
        reply_markup=main_menu_keyboard(lang),
    )


# ============================================================
# STATUS CHECK
# ============================================================

def display_datetime(value: Any) -> str:
    """Показывает дату в удобном виде; неизвестный формат оставляет как есть."""
    if not value:
        return ""
    raw = str(value).strip()
    try:
        from datetime import datetime
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.strftime("%d.%m.%Y %H:%M")
    except (ValueError, TypeError):
        return raw[:80]


async def lookup_status(message: Message, state: FSMContext, code: str):
    data = await state.get_data()
    lang = get_lang(data)
    code = code.strip().upper()
    if not re.fullmatch(r"EK-[A-Z0-9]{6,20}", code):
        await message.answer(TEXT[lang]["bad_code"], reply_markup=back_menu_keyboard(lang))
        return

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=6.0)) as client:
            response = await client.get(f"{API}/api/v1/reports/{code}")
        if response.status_code == 404:
            await message.answer(TEXT[lang]["not_found"], reply_markup=main_menu_keyboard(lang))
            await state.set_state(None)
            return
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Некорректный формат ответа API")

        raw_status = str(result.get("status", "—"))
        status = TEXT[lang]["status_names"].get(raw_status, raw_status)
        safe_code = html.escape(str(result.get("public_code", code)))
        lines = [
            TEXT[lang]["status_result"].format(
                code=safe_code,
                status=html.escape(status[:100])
            )
        ]

        created_at = display_datetime(result.get("created_at"))
        if created_at:
            lines.append(TEXT[lang]["status_created"].format(date=html.escape(created_at)))

        updated_at = display_datetime(result.get("updated_at"))
        if updated_at and updated_at != created_at:
            lines.append(TEXT[lang]["status_updated"].format(date=html.escape(updated_at)))

        department = result.get("department") or result.get("responsible_department")
        if department:
            lines.append(TEXT[lang]["department"].format(
                department=html.escape(str(department)[:200])
            ))

        # API публикует только те обновления, которые разрешено видеть заявителю.
        updates = result.get("public_updates") or result.get("updates") or []
        safe_updates = []
        if isinstance(updates, list):
            for item in updates[-6:]:
                if not isinstance(item, dict):
                    continue
                message_text = item.get("message") or item.get("text") or item.get("description")
                if not message_text:
                    continue
                date_text = display_datetime(item.get("created_at") or item.get("date"))
                prefix = f"• <b>{html.escape(date_text)}</b>\n" if date_text else "• "
                safe_updates.append(prefix + html.escape(str(message_text)[:650]))

        lines.append(TEXT[lang]["public_updates"].format(
            updates="\n\n".join(safe_updates) if safe_updates else TEXT[lang]["no_updates"]
        ))

        final_answer = result.get("final_response") or result.get("final_answer")
        if final_answer:
            lines.append(TEXT[lang]["final_response"].format(
                answer=html.escape(str(final_answer)[:1200])
            ))
            final_date = display_datetime(
                result.get("final_response_at") or result.get("final_answer_at")
            )
            if final_date:
                lines.append(TEXT[lang]["final_response_date"].format(
                    date=html.escape(final_date)
                ))

        # Telegram ограничивает длину одного сообщения 4096 символами.
        output = "\n\n".join(lines)
        if len(output) > 3900:
            output = output[:3880] + "\n…"
        await message.answer(output, reply_markup=main_menu_keyboard(lang))
        await state.set_state(None)

    except (httpx.RequestError, httpx.HTTPStatusError, ValueError, TypeError):
        await message.answer(TEXT[lang]["service_error"], reply_markup=main_menu_keyboard(lang))
        await state.set_state(None)


async def status_code(message: Message, state: FSMContext):
    await lookup_status(message, state, message.text or "")


# ============================================================
# CANCEL / COMMANDS
# ============================================================

async def cancel(message: Message, state: FSMContext):
    data = await state.get_data()
    lang = get_lang(data)
    await state.clear()
    await message.answer(TEXT[lang]["cancelled"], reply_markup=main_menu_keyboard(lang))


async def status_command(message: Message, state: FSMContext):
    parts = (message.text or "").split(maxsplit=1)
    data = await state.get_data()
    lang = get_lang(data)
    if len(parts) != 2:
        await message.answer(TEXT[lang]["ask_code"])
        await state.set_state(Form.status_code)
        return
    await state.set_state(Form.status_code)
    await lookup_status(message, state, parts[1])


async def cancel_callback(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    lang = get_lang(data)
    await state.clear()
    await callback.message.edit_text(TEXT[lang]["cancelled"], reply_markup=main_menu_keyboard(lang))


# ============================================================
# MAIN
# ============================================================

async def main():
    bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())

    # Commands
    dp.message.register(start, CommandStart())
    dp.message.register(cancel, Command("cancel"))
    dp.message.register(show_menu, Command("menu"))
    dp.message.register(finish_attachments_command, Command("done"), Form.attachments)
    dp.message.register(status_command, Command("status"))

    # Callback actions
    dp.callback_query.register(warning_accept, F.data == "warning:accept")
    dp.callback_query.register(warning_decline, F.data == "warning:decline")
    dp.callback_query.register(choose_language, F.data.startswith("lang:"))
    dp.callback_query.register(menu_action, F.data.startswith("menu:"))
    dp.callback_query.register(category_selected, F.data.startswith("category:"))
    dp.callback_query.register(region_selected, F.data.startswith("region:"))
    dp.callback_query.register(skip_location, F.data.startswith("skip:"))
    dp.callback_query.register(finish_attachments, F.data == "attachments:done")
    dp.callback_query.register(submit_report, F.data == "report:submit")
    dp.callback_query.register(edit_report_description, F.data == "report:edit")
    dp.callback_query.register(cancel_callback, F.data == "form:cancel")

    # State-bound messages
    dp.message.register(status_code, Form.status_code)
    dp.message.register(district, Form.district)
    dp.message.register(description, Form.description)
    dp.message.register(upload_attachment, Form.attachments)

    print("Элдик Көзөмөл: Telegram-бот запущен.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
