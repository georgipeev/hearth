"""Daily family-friendly Joke & Trivia service with offline fallback bank."""

from __future__ import annotations

import hashlib
import html
import random
from datetime import date
from typing import Any

import aiohttp

OFFLINE_JOKES: list[dict[str, str]] = [
    {"setup": "Why don't scientists trust atoms?", "punchline": "Because they make up everything!"},
    {"setup": "What do you call a fake noodle?", "punchline": "An impasta."},
    {"setup": "Why did the scarecrow win an award?", "punchline": "Because he was outstanding in his field."},
    {"setup": "What do you call cheese that isn't yours?", "punchline": "Nacho cheese."},
    {"setup": "Why couldn't the bicycle stand up by itself?", "punchline": "It was two-tired."},
    {"setup": "What did the ocean say to the beach?", "punchline": "Nothing, it just waved."},
    {"setup": "Why did the math book look so sad?", "punchline": "Because it had too many problems."},
    {"setup": "What do you call a bear with no teeth?", "punchline": "A gummy bear."},
    {"setup": "Why do seagulls fly over the sea?", "punchline": "Because if they flew over the bay, they'd be bagels."},
    {"setup": "What has ears but cannot hear?", "punchline": "A cornfield."},
    {"setup": "How do you organize a space party?", "punchline": "You planet."},
    {"setup": "Why did the golfer bring two pairs of pants?", "punchline": "In case he got a hole in one."},
    {"setup": "What do you call a sleeping dinosaur?", "punchline": "A dino-snore."},
    {"setup": "Why are frogs so happy?", "punchline": "They eat whatever bugs them."},
]

OFFLINE_TRIVIA: list[dict[str, Any]] = [
    {
        "category": "Science",
        "question": "Which planet in our solar system has the most known moons?",
        "answer": "Saturn",
        "choices": ["Jupiter", "Saturn", "Uranus", "Neptune"],
    },
    {
        "category": "Geography",
        "question": "What is the smallest country in the world by land area?",
        "answer": "Vatican City",
        "choices": ["Monaco", "San Marino", "Vatican City", "Liechtenstein"],
    },
    {
        "category": "Nature",
        "question": "How many hearts does an octopus have?",
        "answer": "Three",
        "choices": ["One", "Two", "Three", "Four"],
    },
    {
        "category": "History",
        "question": "In what year did humans first land on the Moon?",
        "answer": "1969",
        "choices": ["1965", "1969", "1971", "1973"],
    },
    {
        "category": "Science",
        "question": "What is the only metal that is liquid at standard room temperature?",
        "answer": "Mercury",
        "choices": ["Gallium", "Mercury", "Lead", "Zinc"],
    },
    {
        "category": "Geography",
        "question": "Which river flows through Cairo, Egypt?",
        "answer": "The Nile",
        "choices": ["The Tigris", "The Amazon", "The Nile", "The Danube"],
    },
    {
        "category": "Space",
        "question": "Roughly how long does sunlight take to reach Earth?",
        "answer": "About 8 minutes",
        "choices": ["8 seconds", "About 8 minutes", "About 1 hour", "About 24 hours"],
    },
    {
        "category": "Animals",
        "question": "What is a group of flamingos called?",
        "answer": "A flamboyance",
        "choices": ["A parliament", "A flamboyance", "A murder", "A dazzle"],
    },
    {
        "category": "Music",
        "question": "How many keys are on a standard full-size piano?",
        "answer": "88",
        "choices": ["72", "76", "84", "88"],
    },
    {
        "category": "Food",
        "question": "Which country is the origin of the croissant's predecessor, the kipferl?",
        "answer": "Austria",
        "choices": ["France", "Austria", "Italy", "Belgium"],
    },
]

_daily_cache: dict[str, dict[str, Any]] = {}


def _day_index(seed_key: str, length: int) -> int:
    digest = hashlib.sha256(seed_key.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % length


async def _fetch_live_joke() -> dict[str, str] | None:
    url = "https://official-joke-api.appspot.com/jokes/general/random"
    timeout = aiohttp.ClientTimeout(total=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
        item = data[0] if isinstance(data, list) and data else data
        if isinstance(item, dict) and item.get("setup") and item.get("punchline"):
            return {
                "setup": str(item["setup"]).strip(),
                "punchline": str(item["punchline"]).strip(),
            }
    except Exception:
        return None
    return None


async def _fetch_live_trivia() -> dict[str, Any] | None:
    url = "https://opentdb.com/api.php"
    params = {"amount": 1, "type": "multiple", "difficulty": "easy"}
    timeout = aiohttp.ClientTimeout(total=5)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
        results = data.get("results") or []
        if not results:
            return None
        row = results[0]
        answer = html.unescape(row["correct_answer"])
        choices = [html.unescape(c) for c in row.get("incorrect_answers", [])] + [answer]
        random.shuffle(choices)
        return {
            "category": html.unescape(row.get("category", "General")).replace("Entertainment: ", "").replace("Science: ", ""),
            "question": html.unescape(row["question"]),
            "answer": answer,
            "choices": choices,
        }
    except Exception:
        return None


async def get_daily_content(refresh: bool = False) -> dict[str, Any]:
    today = date.today().isoformat()
    if not refresh and today in _daily_cache:
        return _daily_cache[today]

    joke = await _fetch_live_joke()
    trivia = await _fetch_live_trivia()

    if not joke:
        if refresh:
            joke = random.choice(OFFLINE_JOKES)
        else:
            joke = OFFLINE_JOKES[_day_index(f"joke-{today}", len(OFFLINE_JOKES))]

    if not trivia:
        if refresh:
            trivia = dict(random.choice(OFFLINE_TRIVIA))
        else:
            trivia = dict(OFFLINE_TRIVIA[_day_index(f"trivia-{today}", len(OFFLINE_TRIVIA))])

    payload = {
        "date": today,
        "joke": joke,
        "trivia": trivia,
    }
    _daily_cache[today] = payload
    return payload
