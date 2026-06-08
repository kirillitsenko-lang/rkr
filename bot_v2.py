import asyncio
import os
import logging
import json
import sqlite3
from datetime import datetime
from typing import Dict, Any

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv

# ======================= НАСТРОЙКА =======================
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "8932642480:AAF9gVo5_z1Y-kLRi1PAfe4XIOPFMfeslaE")

# Правильные ID групп и менеджера
GROUP_CONNECT = -5149368745   # группа "Подключение к парку"
GROUP_SHIFT = -5033200090     # группа "Активация смен"
MANAGER_ID = 5538506747       # личный чат менеджера

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ======================= БАЗА ДАННЫХ =======================
DB_FILE = "bot_v2.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            phone TEXT,
            status TEXT DEFAULT 'new',
            full_name TEXT,
            reg_date TEXT
        )
    ''')
    cur.execute('''
        CREATE TABLE IF NOT EXISTS connection_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            req_type TEXT,
            data TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )
    ''')
    cur.execute('''
        CREATE TABLE IF NOT EXISTS shift_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            shift_data TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_db()

def get_user(user_id: int) -> Dict[str, Any]:
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT phone, status, full_name FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        return {"phone": row[0], "status": row[1], "full_name": row[2]}
    return None

def set_user_status(user_id: int, status: str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("UPDATE users SET status = ? WHERE user_id = ?", (status, user_id))
    conn.commit()
    conn.close()

def save_user(user_id: int, phone: str, full_name: str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "INSERT OR REPLACE INTO users (user_id, phone, status, full_name, reg_date) VALUES (?, ?, ?, ?, ?)",
        (user_id, phone, 'new', full_name, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def update_user_phone(user_id: int, phone: str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("UPDATE users SET phone = ? WHERE user_id = ?", (phone, user_id))
    conn.commit()
    conn.close()

def save_connection_request(user_id: int, req_type: str, data: dict) -> int:
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO connection_requests (user_id, req_type, data, status, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, req_type, json.dumps(data, ensure_ascii=False), 'pending', datetime.now().isoformat())
    )
    req_id = cur.lastrowid
    conn.commit()
    conn.close()
    return req_id

def save_shift_request(user_id: int, shift_data: dict) -> int:
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO shift_requests (user_id, shift_data, status, created_at) VALUES (?, ?, ?, ?)",
        (user_id, json.dumps(shift_data, ensure_ascii=False), 'pending', datetime.now().isoformat())
    )
    req_id = cur.lastrowid
    conn.commit()
    conn.close()
    return req_id

def update_connection_request_status(req_id: int, status: str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("UPDATE connection_requests SET status = ? WHERE id = ?", (status, req_id))
    conn.commit()
    conn.close()

def update_shift_request_status(req_id: int, status: str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("UPDATE shift_requests SET status = ? WHERE id = ?", (status, req_id))
    conn.commit()
    conn.close()

def get_pending_connection_request(user_id: int) -> dict:
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT id, req_type, data, status FROM connection_requests WHERE user_id = ? AND status = 'pending' ORDER BY created_at DESC LIMIT 1", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        return {"id": row[0], "type": row[1], "data": json.loads(row[2]), "status": row[3]}
    return None

# ======================= КЛАВИАТУРЫ =======================
def get_main_keyboard(status: str):
    if status == 'connected':
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📅 Записаться на смену", callback_data="new_shift")],
            [InlineKeyboardButton(text="❓ Сложный вопрос", callback_data="complex_question")]
        ])
    elif status == 'pending_connection':
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏳ Заявка рассматривается", callback_data="pending_info")],
            [InlineKeyboardButton(text="❓ Сложный вопрос", callback_data="complex_question")]
        ])
    else:  # new или rejected
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔌 Подключиться к парку", callback_data="connect_park")],
            [InlineKeyboardButton(text="❓ Сложный вопрос", callback_data="complex_question")]
        ])

def get_connect_type_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📄 Подключиться по СМЗ", callback_data="connect_type_smz")],
        [InlineKeyboardButton(text="🏢 ИП", callback_data="connect_type_ip")],
        [InlineKeyboardButton(text="👔 Парковый сотрудник", callback_data="connect_type_park_employee")],
        [InlineKeyboardButton(text="✅ Уже подключен к парку", callback_data="connect_type_already")]
    ])

def get_connection_buttons(req_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Водитель подключен", callback_data=f"conn_approve_{req_id}")],
        [InlineKeyboardButton(text="❌ Водителю отказано", callback_data=f"conn_reject_{req_id}")]
    ])

def get_shift_buttons(req_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Активировать смену", callback_data=f"shift_approve_{req_id}")]
    ])

# ======================= FSM =======================
class ConnectForm(StatesGroup):
    type = State()
    passport = State()
    license = State()
    sts = State()
    email = State()
    phone_work = State()
    inn = State()
    sno = State()
    snils = State()
    full_name_already = State()
    phone_already = State()

class ShiftForm(StatesGroup):
    city = State()
    full_name = State()
    date = State()
    start_time = State()
    duration = State()
    phone = State()

class ComplexForm(StatesGroup):
    text = State()
    phone = State()

# ======================= ОБРАБОТЧИКИ =======================
@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    user = get_user(user_id)
    
    if not user:
        contact_kb = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="📱 Отправить номер телефона", request_contact=True)]],
            resize_keyboard=True, one_time_keyboard=True
        )
        await message.answer(
            "Для работы с ботом необходимо подтвердить ваш номер телефона.\n"
            "Нажмите кнопку ниже и разрешите отправку контакта.",
            reply_markup=contact_kb
        )
        await state.set_state("waiting_contact")
    else:
        await show_main_menu(message, user)

async def show_main_menu(message: Message, user: dict):
    status = user.get("status", "new")
    if status == "connected":
        await message.answer(
            "✅ Вы подключены к парку. Вы можете записываться на смены.",
            reply_markup=get_main_keyboard("connected")
        )
    elif status == "pending_connection":
        pending_req = get_pending_connection_request(message.from_user.id)
        if pending_req:
            await message.answer(
                "⏳ Ваша заявка на подключение к парку рассматривается.\n"
                "Менеджер свяжется с вами в ближайшее время.",
                reply_markup=get_main_keyboard("pending_connection")
            )
        else:
            set_user_status(message.from_user.id, "new")
            await message.answer(
                "Добро пожаловать! Выберите действие:",
                reply_markup=get_main_keyboard("new")
            )
    elif status == "rejected":
        await message.answer(
            "❌ Ваша предыдущая заявка была отклонена.\n"
            "Вы можете подать новую заявку.",
            reply_markup=get_main_keyboard("rejected")
        )
    else:
        await message.answer(
            "Добро пожаловать! Выберите действие:",
            reply_markup=get_main_keyboard("new")
        )

@dp.message(F.contact, StateFilter("waiting_contact"))
async def process_contact(message: Message, state: FSMContext):
    phone = message.contact.phone_number
    user_id = message.from_user.id
    full_name = message.contact.first_name or message.from_user.full_name
    save_user(user_id, phone, full_name)
    await message.answer("✅ Номер телефона подтверждён!", reply_markup=ReplyKeyboardRemove())
    user = get_user(user_id)
    await show_main_menu(message, user)
    await state.clear()

@dp.callback_query(F.data == "pending_info")
async def pending_info(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer("Ваша заявка на подключение ещё рассматривается. Пожалуйста, ожидайте.")
    await callback.message.delete_reply_markup()

@dp.callback_query(F.data == "connect_park")
async def connect_park(callback: CallbackQuery, state: FSMContext):
    user = get_user(callback.from_user.id)
    if user.get("status") == "connected":
        await callback.answer("Вы уже подключены! Используйте запись на смены.")
        return
    if user.get("status") == "pending_connection":
        await callback.answer("У вас уже есть заявка на рассмотрении.")
        return
    await callback.message.answer("Выберите вариант подключения:", reply_markup=get_connect_type_keyboard())
    await callback.answer()

@dp.callback_query(F.data.startswith("connect_type_"))
async def connect_type_selected(callback: CallbackQuery, state: FSMContext):
    type_map = {
        "connect_type_smz": "smz",
        "connect_type_ip": "ip",
        "connect_type_park_employee": "park_employee",
        "connect_type_already": "already_connected"
    }
    req_type = type_map.get(callback.data)
    if not req_type:
        return
    await state.update_data(req_type=req_type)
    if req_type == "already_connected":
        await callback.message.answer("Введите ваше ФИО:")
        await state.set_state(ConnectForm.full_name_already)
    else:
        await callback.message.answer(
            "📸 Отправьте фото 2-3 страницы паспорта и прописки (можно несколько фото).\n"
            "После отправки всех фото нажмите /next"
        )
        await state.set_state(ConnectForm.passport)
    await callback.answer()

# ---- Паспорт ----
@dp.message(ConnectForm.passport, F.photo)
async def process_passport_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("passport_photos", [])
    photos.append(message.photo[-1].file_id)
    await state.update_data(passport_photos=photos)
    await message.answer("✅ Фото паспорта принято. Отправьте ещё или /next")

@dp.message(Command("next"), StateFilter(ConnectForm.passport))
async def next_from_passport(message: Message, state: FSMContext):
    data = await state.get_data()
    if not data.get("passport_photos"):
        await message.answer("Отправьте хотя бы одно фото паспорта.")
        return
    await message.answer("📸 Отправьте фото водительского удостоверения (лицевая и оборотная). /next для продолжения")
    await state.set_state(ConnectForm.license)

# ---- Права ----
@dp.message(ConnectForm.license, F.photo)
async def process_license_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("license_photos", [])
    photos.append(message.photo[-1].file_id)
    await state.update_data(license_photos=photos)
    await message.answer("✅ Фото прав принято. Отправьте ещё или /next")

@dp.message(Command("next"), StateFilter(ConnectForm.license))
async def next_from_license(message: Message, state: FSMContext):
    data = await state.get_data()
    if not data.get("license_photos"):
        await message.answer("Отправьте хотя бы одно фото прав.")
        return
    await message.answer("📸 Отправьте фото СТС (лицевая и оборотная). /next для продолжения")
    await state.set_state(ConnectForm.sts)

# ---- СТС ----
@dp.message(ConnectForm.sts, F.photo)
async def process_sts_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("sts_photos", [])
    photos.append(message.photo[-1].file_id)
    await state.update_data(sts_photos=photos)
    await message.answer("✅ Фото СТС принято. Отправьте ещё или /next")

@dp.message(Command("next"), StateFilter(ConnectForm.sts))
async def next_from_sts(message: Message, state: FSMContext):
    data = await state.get_data()
    req_type = data.get("req_type")
    if req_type in ["smz", "ip"]:
        await message.answer("Введите ваш e-mail:")
        await state.set_state(ConnectForm.email)
    elif req_type == "park_employee":
        await message.answer("Введите номер телефона для работы в Яндексе:")
        await state.set_state(ConnectForm.phone_work)

# ---- e-mail ----
@dp.message(ConnectForm.email)
async def process_email(message: Message, state: FSMContext):
    await state.update_data(email=message.text)
    await message.answer("Введите ваш ИНН:")
    await state.set_state(ConnectForm.inn)

# ---- ИНН ----
@dp.message(ConnectForm.inn)
async def process_inn(message: Message, state: FSMContext):
    await state.update_data(inn=message.text)
    req_type = (await state.get_data()).get("req_type")
    if req_type == "ip":
        await message.answer("Введите СНО (система налогообложения):")
        await state.set_state(ConnectForm.sno)
    else:
        await message.answer("Введите СНИЛС:")
        await state.set_state(ConnectForm.snils)

# ---- СНО ----
@dp.message(ConnectForm.sno)
async def process_sno(message: Message, state: FSMContext):
    await state.update_data(sno=message.text)
    await message.answer("Введите номер телефона для работы в Яндексе:")
    await state.set_state(ConnectForm.phone_work)

# ---- СНИЛС ----
@dp.message(ConnectForm.snils)
async def process_snils(message: Message, state: FSMContext):
    await state.update_data(snils=message.text)
    await message.answer("Введите номер телефона для работы в Яндексе:")
    await state.set_state(ConnectForm.phone_work)

# ---- Телефон для работы ----
@dp.message(ConnectForm.phone_work)
async def process_phone_work(message: Message, state: FSMContext):
    await state.update_data(phone_work=message.text)
    data = await state.get_data()
    req_type = data["req_type"]
    user = get_user(message.from_user.id)
    
    text = f"📋 **НОВАЯ ЗАЯВКА НА ПОДКЛЮЧЕНИЕ**\n\n"
    text += f"👤 Пользователь: @{message.from_user.username or 'нет'} (ID: {message.from_user.id})\n"
    text += f"📞 Телефон (подтверждён): {user['phone']}\n"
    text += f"🔹 Тип: {req_type.upper()}\n\n"
    text += "**Предоставленные данные:**\n"
    
    if req_type == "smz":
        text += f"📧 e-mail: {data.get('email')}\n"
        text += f"📑 ИНН: {data.get('inn')}\n"
        text += f"🆔 СНИЛС: {data.get('snils')}\n"
        text += f"📞 Рабочий телефон: {data.get('phone_work')}\n"
    elif req_type == "ip":
        text += f"📧 e-mail: {data.get('email')}\n"
        text += f"📑 ИНН: {data.get('inn')}\n"
        text += f"💰 СНО: {data.get('sno')}\n"
        text += f"📞 Рабочий телефон: {data.get('phone_work')}\n"
    elif req_type == "park_employee":
        text += f"📞 Рабочий телефон: {data.get('phone_work')}\n"
    
    text += "\n📎 Фото документов приложены ниже."
    
    request_data = {
        "passport_photos": data.get("passport_photos", []),
        "license_photos": data.get("license_photos", []),
        "sts_photos": data.get("sts_photos", []),
        "email": data.get("email"),
        "inn": data.get("inn"),
        "sno": data.get("sno"),
        "snils": data.get("snils"),
        "phone_work": data.get("phone_work")
    }
    req_id = save_connection_request(message.from_user.id, req_type, request_data)
    
    try:
        await bot.send_message(GROUP_CONNECT, text, parse_mode="Markdown", reply_markup=get_connection_buttons(req_id))
        for i, fid in enumerate(data.get("passport_photos", [])):
            await bot.send_photo(GROUP_CONNECT, fid, caption=f"📄 Паспорт фото {i+1}")
        for i, fid in enumerate(data.get("license_photos", [])):
            await bot.send_photo(GROUP_CONNECT, fid, caption=f"🚗 Права фото {i+1}")
        for i, fid in enumerate(data.get("sts_photos", [])):
            await bot.send_photo(GROUP_CONNECT, fid, caption=f"📑 СТС фото {i+1}")
        logger.info(f"Заявка на подключение от {message.from_user.id} отправлена")
        await message.answer(
            "✅ **Ваша заявка на подключение отправлена!**\n\n"
            "Менеджер рассмотрит её в ближайшее время и свяжется с вами.\n\n"
            "Статус заявки можно проверить командой /start"
        )
        set_user_status(message.from_user.id, "pending_connection")
    except Exception as e:
        logger.error(f"Ошибка: {e}")
        await message.answer("❌ Ошибка при отправке заявки. Попробуйте позже.")
    await state.clear()

# ---- Уже подключен ----
@dp.message(ConnectForm.full_name_already)
async def process_already_fullname(message: Message, state: FSMContext):
    await state.update_data(full_name_already=message.text)
    await message.answer("Введите ваш контактный номер телефона:")
    await state.set_state(ConnectForm.phone_already)

@dp.message(ConnectForm.phone_already)
async def process_already_phone(message: Message, state: FSMContext):
    await state.update_data(phone_already=message.text)
    data = await state.get_data()
    user = get_user(message.from_user.id)
    text = f"📋 **ЗАЯВКА НА ПОДКЛЮЧЕНИЕ (УЖЕ ПОДКЛЮЧЁН)**\n\n"
    text += f"👤 Пользователь: @{message.from_user.username or 'нет'} (ID: {message.from_user.id})\n"
    text += f"📞 Телефон (подтверждён): {user['phone']}\n"
    text += f"📝 ФИО: {data['full_name_already']}\n"
    text += f"📞 Контактный телефон: {data['phone_already']}\n"
    request_data = {"full_name": data['full_name_already'], "phone": data['phone_already']}
    req_id = save_connection_request(message.from_user.id, "already_connected", request_data)
    try:
        await bot.send_message(GROUP_CONNECT, text, parse_mode="Markdown", reply_markup=get_connection_buttons(req_id))
        await message.answer("✅ Заявка отправлена. Менеджер рассмотрит её.")
        set_user_status(message.from_user.id, "pending_connection")
    except Exception as e:
        await message.answer("❌ Ошибка при отправке заявки.")
    await state.clear()

# ---- Кнопки менеджера ----
@dp.callback_query(F.data.startswith("conn_approve_"))
async def approve_connection(callback: CallbackQuery):
    req_id = int(callback.data.split("_")[2])
    update_connection_request_status(req_id, "approved")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM connection_requests WHERE id = ?", (req_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        user_id = row[0]
        set_user_status(user_id, "connected")
        await bot.send_message(user_id, "✅ **Ваша заявка одобрена!** Теперь вы можете записываться на смены.")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("✅ Подключен")

@dp.callback_query(F.data.startswith("conn_reject_"))
async def reject_connection(callback: CallbackQuery):
    req_id = int(callback.data.split("_")[2])
    update_connection_request_status(req_id, "rejected")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM connection_requests WHERE id = ?", (req_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        user_id = row[0]
        set_user_status(user_id, "rejected")
        await bot.send_message(user_id, "❌ **Заявка отклонена.** Свяжитесь с менеджером для уточнений.")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("❌ Отказано")

# ---- Запись на смену ----
@dp.callback_query(F.data == "new_shift")
async def new_shift(callback: CallbackQuery, state: FSMContext):
    user = get_user(callback.from_user.id)
    if user.get("status") != "connected":
        await callback.answer("❌ Доступ запрещён. Сначала подключитесь к парку.")
        return
    await callback.message.answer("Введите ваш город:")
    await state.set_state(ShiftForm.city)
    await callback.answer()

@dp.message(ShiftForm.city)
async def shift_city(m: Message, state: FSMContext):
    await state.update_data(city=m.text)
    await m.answer("Введите ваши ФИО полностью:")
    await state.set_state(ShiftForm.full_name)

@dp.message(ShiftForm.full_name)
async def shift_fullname(m: Message, state: FSMContext):
    await state.update_data(full_name=m.text)
    await m.answer("Введите дату смены (ДД.ММ.ГГГГ, например 01.01.1984):")
    await state.set_state(ShiftForm.date)

@dp.message(ShiftForm.date)
async def shift_date(m: Message, state: FSMContext):
    date_str = m.text.strip()
    try:
        datetime.strptime(date_str, "%d.%m.%Y")
    except ValueError:
        await m.answer("❌ Неверный формат. Используйте ДД.ММ.ГГГГ")
        return
    await state.update_data(date=date_str)
    await m.answer("Введите время начала (ЧЧ:ММ):")
    await state.set_state(ShiftForm.start_time)

@dp.message(ShiftForm.start_time)
async def shift_start_time(m: Message, state: FSMContext):
    time_str = m.text.strip()
    if len(time_str) != 5 or time_str[2] != ':':
        await m.answer("❌ Неверный формат. Используйте ЧЧ:ММ")
        return
    await state.update_data(start_time=time_str)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="12 часов", callback_data="shift_duration_12"),
         InlineKeyboardButton(text="24 часа", callback_data="shift_duration_24")]
    ])
    await m.answer("Длительность смены:", reply_markup=kb)
    await state.set_state(ShiftForm.duration)

@dp.callback_query(ShiftForm.duration, F.data.startswith("shift_duration_"))
async def shift_duration(callback: CallbackQuery, state: FSMContext):
    duration = "12" if callback.data == "shift_duration_12" else "24"
    await state.update_data(duration=duration)
    await callback.message.answer("Ваш номер телефона (с +7):")
    await state.set_state(ShiftForm.phone)
    await callback.answer()

@dp.message(ShiftForm.phone)
async def shift_phone(m: Message, state: FSMContext):
    await state.update_data(phone=m.text)
    data = await state.get_data()
    shift_text = (f"📅 **ЗАЯВКА НА СМЕНУ**\n\n"
                  f"👤 ФИО: {data['full_name']}\n"
                  f"🌆 Город: {data['city']}\n"
                  f"📅 Дата: {data['date']}\n"
                  f"⏰ Начало: {data['start_time']}\n"
                  f"🕒 Длительность: {data['duration']} ч\n"
                  f"📞 Телефон: {data['phone']}\n"
                  f"🆔 User ID: {m.from_user.id}\n"
                  f"👤 Username: @{m.from_user.username or 'нет'}")
    shift_data = {k: data[k] for k in ["city","full_name","date","start_time","duration","phone"]}
    req_id = save_shift_request(m.from_user.id, shift_data)
    try:
        await bot.send_message(GROUP_SHIFT, shift_text, parse_mode="Markdown", reply_markup=get_shift_buttons(req_id))
        await m.answer("✅ Заявка на смену принята! Менеджер активирует её.")
    except Exception as e:
        await m.answer("❌ Ошибка отправки.")
    await state.clear()

@dp.callback_query(F.data.startswith("shift_approve_"))
async def approve_shift(callback: CallbackQuery):
    req_id = int(callback.data.split("_")[2])
    update_shift_request_status(req_id, "approved")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT user_id, shift_data FROM shift_requests WHERE id = ?", (req_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        user_id = row[0]
        sd = json.loads(row[1])
        await bot.send_message(user_id, f"✅ **Смена активирована!**\n📅 {sd['date']} {sd['start_time']} ({sd['duration']} ч)")
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("✅ Активирована")

# ---- Сложный вопрос ----
@dp.callback_query(F.data == "complex_question")
async def complex_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Опишите вашу проблему:")
    await state.set_state(ComplexForm.text)
    await callback.answer()

@dp.message(ComplexForm.text)
async def complex_text(m: Message, state: FSMContext):
    await state.update_data(text=m.text)
    await m.answer("Ваш номер телефона (с +7):")
    await state.set_state(ComplexForm.phone)

@dp.message(ComplexForm.phone)
async def complex_phone(m: Message, state: FSMContext):
    phone = m.text
    data = await state.get_data()
    report = (f"🔧 **СЛОЖНЫЙ ВОПРОС**\n\n"
              f"👤 @{m.from_user.username or 'нет'} (ID: {m.from_user.id})\n"
              f"📞 {phone}\n"
              f"📝 {data['text']}")
    try:
        await bot.send_message(MANAGER_ID, report, parse_mode="Markdown")
        await m.answer("✅ Вопрос передан менеджеру.")
    except Exception:
        await m.answer("❌ Ошибка.")
    await state.clear()

# ---- Сброс и отмена ----
@dp.message(Command("reset"))
async def reset_user(message: Message):
    set_user_status(message.from_user.id, "new")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("DELETE FROM connection_requests WHERE user_id = ?", (message.from_user.id,))
    cur.execute("DELETE FROM shift_requests WHERE user_id = ?", (message.from_user.id,))
    conn.commit()
    conn.close()
    await message.answer("🔄 Статус сброшен.")

@dp.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Действие отменено.")

async def main():
    logger.info("🚀 Бот запущен")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())