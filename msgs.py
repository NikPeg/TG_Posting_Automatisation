import sqlite3
import image_dedup
import logging
from aiogram import types
import os
from telethon import TelegramClient
from dotenv import load_dotenv
import csv
from datetime import datetime, timedelta
import timezone
import adminstat
from contextlib import closing

MESSAGES_DB = "messages.db"

logger = logging.getLogger(__name__)


def init_messages_db():
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS messages (
            message_id INTEGER,
            chat_id INTEGER,
            username TEXT,
            user_id INTEGER,
            current_message_id INTEGER,
            posted BOOLEAN DEFAULT FALSE,
            is_forwarded_from_channel BOOLEAN DEFAULT FALSE,
            views INTEGER DEFAULT 0,
            reactions INTEGER DEFAULT 0,
            PRIMARY KEY (message_id, chat_id)
        )
    ''')
    try:
        cursor.execute('ALTER TABLE messages ADD COLUMN media_group INTEGER DEFAULT NULL')
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute('ALTER TABLE messages ADD COLUMN posted_at TEXT DEFAULT NULL')
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute('ALTER TABLE messages ADD COLUMN user_id INTEGER DEFAULT NULL')
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute('ALTER TABLE messages ADD COLUMN weekday TEXT DEFAULT NULL')
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute('ALTER TABLE messages ADD COLUMN is_poll BOOLEAN DEFAULT FALSE')
    except sqlite3.OperationalError:
        pass
    image_dedup.init_schema(conn)
    conn.commit()
    conn.close()

def get_media_group_ids(mg_id):
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('SELECT message_id FROM messages WHERE media_group = ?', 
                   (mg_id,))
    rows = cursor.fetchall()
    print(rows)
    conn.close()
    return [row[0] for row in rows]


def _format_posted_at(raw: str | None) -> str:
    if not raw:
        return ''
    try:
        dt = datetime.fromisoformat(raw)
        return dt.strftime('%Y/%m/%d %H:%M:%S')
    except Exception:
        return raw


def export_msgs_csv(stat):
    filename = f"msgs_{datetime.now().date()}.csv"
    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter = ';')
        writer.writerow([
            "message_id",
            "current_message_id",
            "username",
            "views",
            "reactions",
            "posted",
            "posted_at"
        ])
        for msg in stat:
            writer.writerow([
                msg["message_id"],
                msg["current_message_id"],
                msg["username"],
                msg["views"],
                msg["reactions"],
                msg["posted"],
                _format_posted_at(msg.get("posted_at"))
            ])
    return filename


def load_messages():
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('SELECT message_id, chat_id, username, user_id, current_message_id, posted, is_forwarded_from_channel, views, reactions, media_group, posted_at, weekday, is_poll, content_hash FROM messages WHERE posted = FALSE')
    rows = cursor.fetchall()
    conn.close()
    return [{'message_id': row[0], 'chat_id': row[1], 'username': row[2], 'user_id': row[3], 'current_message_id': row[4], 'posted': bool(row[5]), 'is_forwarded_from_channel': bool(row[6]), 'views': row[7], 'reactions': row[8], 'media_group': row[9], 'posted_at': row[10], 'weekday': row[11], 'is_poll': bool(row[12]), 'content_hash': row[13]} for row in rows]


def load_all_messages():
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('SELECT message_id, chat_id, username, user_id, current_message_id, posted, is_forwarded_from_channel, views, reactions, media_group, posted_at, weekday, is_poll, content_hash FROM messages')
    rows = cursor.fetchall()
    conn.close()
    return [{'message_id': row[0], 'chat_id': row[1], 'username': row[2], 'user_id': row[3], 'current_message_id': row[4], 'posted': bool(row[5]), 'is_forwarded_from_channel': bool(row[6]), 'views': row[7], 'reactions': row[8], 'media_group': row[9], 'posted_at': row[10], 'weekday': row[11], 'is_poll': bool(row[12]), 'content_hash': row[13]} for row in rows]


def save_messages(messages):
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    for msg in messages:
        cursor.execute('''INSERT INTO messages (message_id, chat_id, username, user_id, current_message_id, posted, is_forwarded_from_channel, views, reactions, media_group)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(message_id, chat_id) DO UPDATE SET
            username=excluded.username, user_id=excluded.user_id, current_message_id=excluded.current_message_id,
            posted=excluded.posted, is_forwarded_from_channel=excluded.is_forwarded_from_channel,
            views=excluded.views, reactions=excluded.reactions, media_group=excluded.media_group''',
                       (msg['message_id'], msg['chat_id'], msg['username'], msg.get('user_id'), msg.get('current_message_id'), msg.get('posted', False), msg.get('is_forwarded_from_channel', False), msg.get('views', 0), msg.get('reactions', 0), msg.get('media_group', None)))
    conn.commit()
    conn.close()


def get_queued_message_keys(user_id):
    init_messages_db()
    with closing(sqlite3.connect(MESSAGES_DB)) as conn:
        return conn.execute(
            'SELECT message_id, chat_id FROM messages WHERE user_id = ? AND posted = FALSE',
            (user_id,),
        ).fetchall()


def clear_queued_messages(user_id, message_keys):
    """Удалить только ещё не опубликованные сообщения из подтверждённого списка."""
    init_messages_db()
    with closing(sqlite3.connect(MESSAGES_DB)) as conn, conn:
        cursor = conn.executemany(
            'DELETE FROM messages WHERE user_id = ? AND posted = FALSE '
            'AND message_id = ? AND chat_id = ?',
            ((user_id, message_id, chat_id) for message_id, chat_id in message_keys),
        )
        return cursor.rowcount


def clear_message(msg_id, adm_id, chat_id=None):
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM messages WHERE message_id = ? AND user_id = ? AND chat_id = COALESCE(?, chat_id)',
                   (msg_id, adm_id, chat_id))
    num = cursor.rowcount
    conn.commit()
    conn.close()
    return num


def clear_posted_messages():
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM messages WHERE posted = TRUE')
    conn.commit()
    conn.close()
    logger.info("Опубликованные сообщения удалены из базы данных")


WEEKDAY_NAMES_RU = {
    'monday': 'понедельник',
    'tuesday': 'вторник',
    'wednesday': 'среда',
    'thursday': 'четверг',
    'friday': 'пятница',
    'saturday': 'суббота',
    'sunday': 'воскресенье',
}

WEEKDAY_NAMES_RU_ACCUSATIVE = {
    'monday': 'понедельник',
    'tuesday': 'вторник',
    'wednesday': 'среду',
    'thursday': 'четверг',
    'friday': 'пятницу',
    'saturday': 'субботу',
    'sunday': 'воскресенье',
}


def save_message_to_db(message: types.Message, image_check=None, content_hash=None):
    init_messages_db()

    weekday = adminstat.get_weekday_mode(message.from_user.id)

    media_group_mode = adminstat.get_media_group_mode(message.from_user.id)
    if hasattr(message, 'media_group_id') and media_group_mode:
        media_group_id = message.media_group_id
        mgid = f' - медиа группа {media_group_id}'
    else: media_group_id = None; mgid = ''

    # Если админ скрыл свой @username, берём ник из ADMIN_UNS по id
    username = message.from_user.username or adminstat.get_admin_un_by_id(message.from_user.id)

    is_forwarded_from_channel = message.forward_origin is not None and hasattr(message.forward_origin, 'chat') and message.forward_origin.chat.type in ['channel']
    is_poll = message.poll is not None
    unique_id, fingerprint = image_check if image_check is not None else (None, None)
    with closing(sqlite3.connect(MESSAGES_DB)) as conn, conn:
        cursor = conn.execute(
            '''INSERT OR IGNORE INTO messages (
                message_id, chat_id, username, user_id, posted, is_forwarded_from_channel,
                views, reactions, media_group, weekday, is_poll, file_unique_id, content_hash
            ) VALUES (?, ?, ?, ?, FALSE, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (message.message_id, message.chat.id, username, message.from_user.id,
             is_forwarded_from_channel, 0, 0, media_group_id, weekday, is_poll, unique_id, content_hash),
        )
        if fingerprint is not None and cursor.rowcount:
            image_dedup.store(conn, message, fingerprint)

    logger.info(f"Сообщение {message.message_id}{mgid} сохранено в базу данных от пользователя {username or message.from_user.id}")

    return {
        'message_id': message.message_id,
        'chat_id': message.chat.id,
        'username': username,
        'user_id': message.from_user.id,
        'posted': False,
        'is_forwarded_from_channel': is_forwarded_from_channel,
        'views': 0,
        'reactions': 0,
        'media_group': media_group_id,
        'weekday': weekday,
        'is_poll': is_poll,
        'content_hash': fingerprint.content_hash if fingerprint is not None else content_hash,
    }


def update_message_posted(message_id, chat_id, current_message_id):
    init_messages_db()
    conn = sqlite3.connect(MESSAGES_DB)
    cursor = conn.cursor()
    cursor.execute(
    'UPDATE messages SET current_message_id = ?, posted = TRUE, posted_at = ? WHERE message_id = ? AND chat_id = ?',
        (current_message_id, timezone.tz_now().isoformat(), message_id, chat_id))
    conn.execute('UPDATE messages SET publication_channel_id=? WHERE message_id=? AND chat_id=?',
                 (os.getenv('CHANNEL_ID'), message_id, chat_id))
    conn.commit()
    conn.close()
    logger.info(f'Сообщение {message_id} обновлено как опубликованное с новым ID {current_message_id}')


async def collect_message_stats():
    load_dotenv(override=True)
    api_id = os.getenv('CORE_API_ID')
    api_hash = os.getenv('CORE_API_HASH')
    channel_id = int(os.getenv('CHANNEL_ID'))

    if not api_id or not api_hash:
        logger.error("CORE_API_ID or CORE_API_HASH not found in .env")
        return
    try:
        async with TelegramClient('session', int(api_id), api_hash) as client:
            init_messages_db()
            now = timezone.tz_now()
            # Допущение: лайки и просмотры учитываются только за первые 24 часа после публикации.
            # Статистика после этого периода может быть неполной — это приемлемо.
            # Таким образом мы не делаем лишних запросов к API для старых постов.
            window_start = (now - timedelta(hours=24)).isoformat()
            conn = sqlite3.connect(MESSAGES_DB)
            cursor = conn.cursor()
            cursor.execute(
                'SELECT message_id, chat_id, current_message_id FROM messages '
                'WHERE posted = TRUE AND current_message_id IS NOT NULL '
                'AND posted_at >= ?',
                (window_start,)
            )
            published_messages = cursor.fetchall()
            conn.close()

            for msg_id, chat_id, current_msg_id in published_messages:
                try:
                    message = await client.get_messages(channel_id, ids=current_msg_id)
                    if message:
                        views = getattr(message, 'views', 0) or 0
                        reactions_count = 0
                        if hasattr(message, 'reactions') and message.reactions:
                            reactions_count = sum(r.count for r in message.reactions.results) if message.reactions.results else 0

                        conn = sqlite3.connect(MESSAGES_DB)
                        cursor = conn.cursor()
                        cursor.execute(
                            'UPDATE messages SET views = ?, reactions = ? '
                            'WHERE message_id = ? AND chat_id = ?',
                            (views, reactions_count, msg_id, chat_id)
                        )
                        conn.commit()
                        conn.close()
                        logger.info(f"Updated stats for message {current_msg_id}: views={views}, reactions={reactions_count}")
                    else:
                        logger.warning(f"Сообщение {current_msg_id} не найдено в канале — удаляем из БД")
                        conn = sqlite3.connect(MESSAGES_DB)
                        cursor = conn.cursor()
                        cursor.execute('DELETE FROM messages WHERE message_id = ? AND chat_id = ?', (msg_id, chat_id))
                        conn.commit()
                        conn.close()
                except Exception as e:
                    logger.error(f"Error fetching stats for message {current_msg_id}: {e}")
    except Exception as e:
        logger.error(f"Error in collect_message_stats: {e}")


async def update_user_ids():
    usernames = os.getenv("ADMIN_UNS", "").split(",")
    user_ids = os.getenv("ADMIN_IDS", "").split(",")

    if len(usernames) != len(user_ids):
        logger.error("Ошибка: Списки имен и ID разной длины!")
        return

    data_to_update = list(zip(user_ids, usernames))

    try:
        conn = sqlite3.connect(MESSAGES_DB)
        cursor = conn.cursor()
        
        cursor.executemany("UPDATE messages SET user_id = ? WHERE username = ?", data_to_update)

        # Обратный бэкфилл: проставляем ник по user_id для сообщений админов,
        # скрывших свой @username (у них username сохранился как NULL)
        cursor.executemany(
            "UPDATE messages SET username = ? WHERE user_id = ? AND username IS NULL",
            [(username, user_id) for user_id, username in data_to_update]
        )

        conn.commit()
        logger.info(f"Успешно обновлено типов пользователей: {len(data_to_update)}")
        
    except sqlite3.Error as e:
        logger.error(f"Ошибка при работе с базой: {e}")
    finally:
        if conn:
            conn.close()
