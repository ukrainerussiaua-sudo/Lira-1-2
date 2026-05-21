import asyncio
import random
import string
import aiohttp
import json
import logging
from utils.fragment_check import check_fragment_page

logger = logging.getLogger(__name__)

TELEGRAM_CHECK_URL = "https://t.me/{}"
FRAGMENT_API_URL = "https://fragment.com/api/usernames/resolve"
LETTERS = string.ascii_lowercase
LETTERS_DIGITS = string.ascii_lowercase + string.digits

BATCH_SIZE = 20
MAX_TRIES = 600
REQUEST_TIMEOUT = 5
SEARCH_TIMEOUT = 55


def _fragment_status_free(status: str, raw: str, username: str) -> bool:
    status_clean = status.strip().lower() if status else ""
    logger.info(f"[FRAGMENT] @{username} | status='{status_clean}'")
    if not status_clean:
        return True
    FREE_STATUSES = {"not_found", "unavailable"}
    if status_clean in FREE_STATUSES:
        return True
    return False


async def check_username_telegram(session: aiohttp.ClientSession, username: str) -> bool:
    try:
        async with session.get(
            TELEGRAM_CHECK_URL.format(username),
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            allow_redirects=True
        ) as resp:
            text = await resp.text()
            if "tgme_page_title" in text or "If you have Telegram" in text:
                return False
            return True
    except Exception:
        return False


async def check_username_fragment(session: aiohttp.ClientSession, username: str) -> bool:
    try:
        async with session.post(
            FRAGMENT_API_URL,
            json={"username": username},
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": "https://fragment.com",
                "Referer": "https://fragment.com/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
        ) as resp:
            raw = await resp.text()
            if raw and "<" in raw and "{" not in raw:
                return True
            if resp.status == 404:
                try:
                    data = json.loads(raw)
                    return _fragment_status_free(data.get("status", ""), raw, username)
                except Exception:
                    return True
            if resp.status != 200:
                return True
            try:
                data = json.loads(raw)
            except Exception:
                return True
            if data.get("error") == "Bad request" or not data.get("status"):
                return await check_fragment_page(session, username)
            return _fragment_status_free(data.get("status", ""), raw, username)
    except asyncio.TimeoutError:
        return True
    except Exception:
        return True


async def check_username_free(session: aiohttp.ClientSession, username: str) -> bool:
    tg_free, frag_free = await asyncio.gather(
        check_username_telegram(session, username),
        check_username_fragment(session, username),
    )
    return tg_free and frag_free


def generate_username(length: int, with_digits: bool,
                      prefix: str = "", suffix: str = "",
                      smart: bool = False, smart2: bool = False,
                      must_contain: str = "") -> str:
    """
    smart=True  → Умный поиск 1 (красивые паттерны cvcvc)
    smart2=True → Умный поиск 2 (Aurora-style: ритмичные, читаемые ники)
    """
    chars = LETTERS_DIGITS if with_digits else LETTERS
    fixed_len = len(prefix) + len(suffix)
    remaining = length - fixed_len
    if remaining <= 0:
        nick = (prefix + suffix)[:length]
        if must_contain and must_contain not in nick:
            pass  # не можем вставить — вернём как есть
        return nick

    vowels = "aeiou"
    consonants = "bcdfghjklmnpqrstvwxyz"

    if smart2:
        # Умный поиск 2 (Aurora) — ритмичные сочетания, популярные буквосочетания
        aurora_patterns = [
            "cvcvc",
            "cvvcv",
            "cvcvv",
            "vcvcv",
            "cvccv",
            "ccvcv",
            "vccvc",
            "cvcvcv",
            "cvvcvc",
            "vcvcvc",
        ]
        popular_starts = ["ka", "ma", "to", "li", "ro", "na", "ve", "ki", "sa", "mo", "de", "ra"]
        popular_ends = ["ix", "ox", "an", "on", "el", "en", "ar", "or", "ik", "ak"]

        use_template = random.random() < 0.5
        if use_template and remaining >= 4:
            start_t = random.choice(popular_starts)
            end_t = random.choice(popular_ends)
            mid_len = remaining - len(start_t) - len(end_t)
            if mid_len >= 0:
                if mid_len == 0:
                    middle = start_t + end_t
                else:
                    mid = ""
                    for i in range(mid_len):
                        mid += random.choice(vowels) if i % 2 == 0 else random.choice(consonants)
                    middle = start_t + mid + end_t
                middle = middle[:remaining]
            else:
                middle = start_t[:remaining]
        else:
            suitable = [p for p in aurora_patterns if len(p) == remaining]
            if suitable:
                pat = random.choice(suitable)
            else:
                pat = "".join(random.choice("cv") for _ in range(remaining))
            middle = ""
            for ch in pat:
                middle += random.choice(consonants) if ch == "c" else random.choice(vowels)

        # Двойная буква иногда
        if remaining >= 3 and random.random() < 0.3:
            pos = random.randint(1, len(middle) - 2)
            middle = (middle[:pos] + middle[pos] + middle[pos:])[:remaining]

        if with_digits and random.random() < 0.25:
            middle = middle[:-1] + str(random.randint(0, 9))

        if not prefix and middle and middle[0].isdigit():
            middle = random.choice(consonants) + middle[1:]

    elif smart:
        # Умный поиск 1 (оригинальный Lira)
        patterns = [
            "cvcvc", "cvvcv", "ccvcc", "cvcvv",
            "vcvcv", "cvccv", "ccvcv", "vccvc",
        ]

        def fill_pattern(pat: str) -> str:
            result = []
            for ch in pat:
                result.append(random.choice(consonants) if ch == "c" else random.choice(vowels))
            return "".join(result)

        suitable = [p for p in patterns if len(p) == remaining]
        if suitable:
            pat = random.choice(suitable)
            middle = fill_pattern(pat)
        else:
            pat = "".join(random.choice("cv") for _ in range(remaining))
            middle = fill_pattern(pat)

        if remaining >= 3 and random.random() < 0.4:
            double_pos = random.choice(["start", "end", "middle"])
            if double_pos == "start":
                middle = (middle[0] + middle)[:remaining]
            elif double_pos == "end":
                middle = (middle + middle[-1])[:remaining]
            else:
                pos = random.randint(1, len(middle) - 2)
                middle = (middle[:pos] + middle[pos] + middle[pos:])[:remaining]

        if with_digits and random.random() < 0.3:
            middle = middle[:-1] + random.choice("0123456789")

        if not prefix and middle and middle[0].isdigit():
            middle = random.choice(consonants) + middle[1:]

    else:
        # Генерация без smart (не используется в текущей логике, оставлена для совместимости)
        if prefix:
            middle = "".join(random.choices(chars, k=remaining))
        else:
            first = random.choice(LETTERS)
            middle = first + "".join(random.choices(chars, k=remaining - 1)) if remaining > 1 else first

    nick = prefix + middle + suffix

    # Вставляем must_contain если задан
    if must_contain and must_contain not in nick:
        mid_part = nick[len(prefix):len(nick) - len(suffix)] if suffix else nick[len(prefix):]
        if len(mid_part) >= 2:
            pos = random.randint(1, len(mid_part) - 1)
            mid_part = (mid_part[:pos] + must_contain + mid_part[pos + 1:])[:len(mid_part)]
        nick = prefix + mid_part + suffix

    return nick[:length]


async def _check_one(session: aiohttp.ClientSession, username: str) -> str | None:
    if await check_username_free(session, username):
        return username
    return None


async def find_free_username(length: int, with_digits: bool,
                              prefix: str = "", suffix: str = "",
                              must_contain: str = "",
                              max_tries: int = MAX_TRIES,
                              smart: bool = False,
                              smart2: bool = False) -> str | None:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    connector = aiohttp.TCPConnector(limit=BATCH_SIZE * 2)

    async def _search():
        async with aiohttp.ClientSession(headers=headers, connector=connector) as session:
            tried = 0
            while tried < max_tries:
                batch_size = min(BATCH_SIZE, max_tries - tried)
                batch = [
                    generate_username(length, with_digits, prefix=prefix, suffix=suffix,
                                      smart=smart, smart2=smart2, must_contain=must_contain)
                    for _ in range(batch_size)
                ]
                tried += batch_size
                results = await asyncio.gather(*[_check_one(session, u) for u in batch])
                for result in results:
                    if result is not None:
                        return result
        return None

    try:
        return await asyncio.wait_for(_search(), timeout=SEARCH_TIMEOUT)
    except asyncio.TimeoutError:
        return None


async def find_free_usernames_batch(count: int, length: int, with_digits: bool,
                                     prefix: str = "", suffix: str = "",
                                     must_contain: str = "",
                                     smart: bool = True,
                                     smart2: bool = False) -> list[str]:
    """Ищет сразу несколько свободных ников (для быстрого поиска)."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    connector = aiohttp.TCPConnector(limit=40)
    found = []

    async def _search():
        async with aiohttp.ClientSession(headers=headers, connector=connector) as session:
            tried = 0
            max_tries = MAX_TRIES * 2
            while tried < max_tries and len(found) < count:
                batch = [
                    generate_username(length, with_digits, prefix=prefix, suffix=suffix,
                                      smart=smart, smart2=smart2, must_contain=must_contain)
                    for _ in range(BATCH_SIZE)
                ]
                tried += BATCH_SIZE
                results = await asyncio.gather(*[_check_one(session, u) for u in batch])
                for result in results:
                    if result is not None and result not in found:
                        found.append(result)
                        if len(found) >= count:
                            break

    try:
        await asyncio.wait_for(_search(), timeout=SEARCH_TIMEOUT * 2)
    except asyncio.TimeoutError:
        pass
    return found
