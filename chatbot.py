import argparse
import json
import os
import random
import re
from typing import Optional

try:
    import requests 
except Exception:  
    requests = None  

try:
    import pyjokes  
except Exception:  
    pyjokes = None  

try:
    import pyttsx3  
except Exception:  
    pyttsx3 = None  



# Expansion Notes

# How to add more functionality:
# 1 - New keywords/intents: create a small helper like is_<intent>_intent(text) and
#    add a handler in the main loop before the generic fallbacks.
# 2 - External APIs: use 'requests' to call APIs (e.g., OpenWeatherMap for richer weather,
#    Wikipedia for facts). Parse JSON and format a short reply.
# 3 - ML/NLP: swap or extend sentiment with transformers/NLTK (tokenization, synonyms,
#    simple classification). You can also add intent classification.
# 4 - Memory: extend MEMORY_FILE to store more keys (e.g., preferred city/language).
# 5 - TTS/UI: pyttsx3 already supported; you could add a GUI/Flask endpoint easily.


GEO_COUNTRY_CODES = os.environ.get("GEO_COUNTRY_CODES", "").strip().lower()

GEO_ALLOWED_PLACE_TYPES = {"city", "town", "municipality"}

def say(text: str, tts_engine):
    print(text)
    if tts_engine is not None:
        try:
            tts_engine.say(text)
            tts_engine.runAndWait()
        except Exception:
            pass

def pick_fact() -> str:
    facts = [
        "Honey never spoils.",
        "Bananas are berries, but strawberries aren't.",
        "Octopuses have three hearts.",
        "Banana flavor is based on an extinct variety.",
        "A day on Venus is longer than a year on Venus.",
        "MEET is fun.",
        "SUKOOOOOOOOOOON",
        "Hot water can freeze faster than cold (Mpemba effect).",
        "Sharks existed before trees.",
        "The Eiffel Tower can be 15 cm taller in summer.",
    ]
    return random.choice(facts)


def detect_city_from_text(text: str) -> Optional[str]:
    lower = text.lower()
    m = re.search(r"\b(?:in|at|for)\s+([a-zA-Z\-\'\s]+)$", lower)
    if m:
        city = m.group(1).strip()
        start = lower.rfind(city)
        if start != -1:
            return text[start : start + len(city)].strip()
        return city.title()
    return None

def _normalize_city(s: str) -> str:
    s = re.sub(r"[^A-Za-z\-\' ]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def is_valid_city_candidate(s: str) -> bool:
    s = _normalize_city(s)
    if not s:
        return False
    letters = re.sub(r"[^A-Za-z]", "", s)
    if len(letters) < 3:  
        return False
    BAD = {
        "yes","no","y","n","cancel","help","support","weather","forecast",
        "joke","fact","bye","goodbye","quit","exit"
    }
    if s.lower() in BAD:
        return False

    if not re.search(r"[aeiouy]", s.lower()):
        return False

    if len(s.split()) > 4:
        return False
    return True


def parse_city_any(text: str) -> Optional[str]:

    city = detect_city_from_text(text)
    if city and is_valid_city_candidate(city):
        return _normalize_city(city)

    m = re.match(r"^\s*(?:weather|forecast)\s+([A-Za-z\-\'\s]+)$", text, flags=re.IGNORECASE)
    if m:
        c = _normalize_city(m.group(1))
        if is_valid_city_candidate(c):
            return c

    t = _normalize_city(text)
    if is_valid_city_candidate(t):
        return t
    return None

# --- Name normalization helpers for geocoding ---
import unicodedata
def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
def _norm_name(s: str) -> str:
    s = _strip_accents(s).lower()
    s = re.sub(r"[^a-z ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()
def _first_label(disp: str) -> str:
    return disp.split(",")[0].strip() if disp else ""




def geocode_city_osm(name: str) -> Optional[dict]:
    if requests is None:
        return None
    try:
        params = {
            "q": name,
            "format": "json",
            "limit": 5,
            "addressdetails": 1,
        }
        if GEO_COUNTRY_CODES:
            params["countrycodes"] = GEO_COUNTRY_CODES
        headers = {"User-Agent": "Y1_TASK-Chatbot/1.0 (contact: local-app)"}
        r = requests.get("https://nominatim.openstreetmap.org/search", params=params, headers=headers, timeout=8)
        if not r.ok:
            return None
        data = r.json()
        if not data:
            return None
        qn = _norm_name(name)
        def acceptable(hit: dict) -> bool:
            cl = str(hit.get("class", ""))
            typ = str(hit.get("type", ""))
            if cl == "place" and typ in GEO_ALLOWED_PLACE_TYPES:
                return True
            if cl == "boundary" and typ == "administrative":
                addrt = str(hit.get("addresstype", ""))
                if addrt in GEO_ALLOWED_PLACE_TYPES:
                    return True
            return False
        # Try to find an exact normalized-name match first
        exact = None
        fallback = None
        for h in data:
            if not acceptable(h):
                continue
            if fallback is None:
                fallback = h  # remember first acceptable
            disp = str(h.get("display_name", "") or "")
            first = _first_label(disp)
            addr = h.get("address", {}) or {}
            candidates = [
                first,
                str(h.get("name", "") or ""),
                addr.get("city", "") or "",
                addr.get("town", "") or "",
                addr.get("municipality", "") or "",
            ]
            norm_candidates = [_norm_name(c) for c in candidates if c]
            if qn and qn in norm_candidates:
                exact = h
                break
        picked = exact or fallback
        if not picked:
            return None
        return {
            "name": picked.get("display_name") or name,
            "lat": picked.get("lat"),
            "lon": picked.get("lon"),
            "type": picked.get("type"),
        }
    except Exception:
        return None


def get_weather_line(city: str) -> str:
    if not city:
        return "Please give me a city."
    if requests is None:
        return "I can't check weather right now (missing 'requests')."

    loc = geocode_city_osm(city)
    if not loc:
        return "I couldn't verify that as a real city/town. Try a fuller query like 'Nazareth, Israel' or 'Paris, France'."
    try:
        lat, lon = loc["lat"], loc["lon"]
        url = f"https://wttr.in/{lat},{lon}?format=3"
        r = requests.get(url, timeout=6)
        if r.ok and r.text.strip():
            return r.text.strip()
        return "I couldn't get the weather right now. Try another city."
    except Exception:
        return "I couldn't reach the weather service."


def parse_name(text: str) -> Optional[str]:
    patterns = [
        r"\bmy name is\s+(.+)$",
        r"\bcall me\s+(.+)$",
        r"\bi am\s+(.+)$",
        r"\bi'm\s+(.+)$",
    ]
    lower = text.lower()
    for pat in patterns:
        m = re.search(pat, lower)
        if m:
            start, end = m.span(1)
            raw = text[start:end].strip()
            raw = raw.rstrip(".!? ")
            return raw.title()
    return None


def make_help() -> str:
    return "\n".join(
        [
            "I can help with:",
            "- hello / hi",
            "- help / support",
            "- weather / forecast (asks city, or confirm last)",
            "- fact (random fun fact)",
            "- joke (a programming joke)",
            "- sentiment <your text here>",
            "- say 'bye' to quit",
        ]
    )


MEMORY_FILE = "memory.json"


def load_memory() -> dict:
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if not isinstance(data, dict):
                    return {"name": None, "last_city": None}
                return {"name": data.get("name"), "last_city": data.get("last_city")}
        except Exception:
            return {"name": None, "last_city": None}
    return {"name": None, "last_city": None}


def save_memory(mem: dict) -> None:
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump({"name": mem.get("name"), "last_city": mem.get("last_city")}, f)
    except Exception:
        pass


def has_any_word(text: str, words: tuple) -> bool:
    for w in words:
        if re.search(rf"\b{re.escape(w)}\b", text):
            return True
    return False


def _squash_repeats(s: str) -> str:
    out = []
    last = None
    for ch in s:
        if ch != last:
            out.append(ch)
            last = ch
    return "".join(out)


def _one_edit(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = 0
        for i in range(len(a)):
            if a[i] != b[i]:
                diff += 1
                if diff > 1:
                    return False
        return diff <= 1
    # make a the shorter
    if len(a) > len(b):
        a, b = b, a
    i = j = 0
    edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            edits += 1
            if edits > 1:
                return False
            j += 1  
    return True


def _close_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if _one_edit(a, b):
        return True
    sa = _squash_repeats(a)
    sb = _squash_repeats(b)
    if sa == sb:
        return True
    return _one_edit(sa, sb)


def match_keywords(text: str, words: tuple) -> bool:

    if has_any_word(text, words):
        return True

    tokens = re.findall(r"[a-z']+", text.lower())
    for tok in tokens:
        for w in words:
            if _close_word(tok, w.lower()):
                return True
    return False


def is_yes(text: str) -> bool:
    t = text.strip().lower()
    if t in ("yes", "y", "yeah", "yup", "ya"):  
        return True
    return _close_word(t, "yes") or _close_word(t, "yeah")


def is_no(text: str) -> bool:
    t = text.strip().lower()
    if t in ("no", "n", "nope", "nah"):
        return True
    return _close_word(t, "no") or _close_word(t, "nah")


def is_sentiment_command(text: str) -> bool:
    low = text.lower()
    if re.match(r"^\s*(sentiment|analyze sentiment)\b", low):
        return True
    if re.search(r"\bsentiment:\s*", low):
        return True
    return False


def extract_sentiment_text(user: str) -> str:
    low = user.lower()
    m = re.match(r"^\s*(sentiment|analyze sentiment)\b\s*(.*)$", low)
    if m:
        start = m.start(2)
        return user[start:].strip()
    m = re.search(r"\bsentiment:\s*(.*)$", low)
    if m:
        start = m.start(1)
        return user[start:].strip()
    return user.strip()


def _lexicon_counts(text: str):
    pos = {
        "good", "great", "awesome", "love", "nice", "happy", "amazing", "cool",
        "fantastic", "perfect", "excellent", "like", "wonderful", "best"
    }
    neg = {
        "bad", "terrible", "hate", "awful", "sad", "angry", "worse", "worst",
        "boring", "ugly", "annoying", "trash", "stupid", "horrible"
    }
    toks = re.findall(r"[a-z']+", text.lower())
    p = sum(1 for t in toks if t in pos)
    n = sum(1 for t in toks if t in neg)
    return p, n, len(toks)


def is_help_intent(text: str) -> bool:
    # Exact words first
    if has_any_word(text, ("help", "support")):
        return True
    tokens = re.findall(r"[a-z']+", text.lower())
    for tok in tokens:
        if 'p' in tok and _close_word(tok, 'help'):
            return True
    return False


def is_greeting_intent(text: str) -> bool:
    if is_sentiment_command(text):
        return False
    t = text.strip().lower()
    return re.match(r'^(hello|hi|hey)\b', t) is not None

# --- Small-talk intent helpers ---
def is_daypart_greeting(text: str) -> Optional[str]:
    """Return the matched daypart ('morning'/'afternoon'/'evening'/'night') or None."""
    m = re.match(r"^\s*good\s+(morning|afternoon|evening|night)\b", text, flags=re.IGNORECASE)
    return m.group(1).lower() if m else None

def is_how_are_you(text: str) -> bool:
    t = text.lower()
    patterns = [
        r"\bhow\s+are\s+you\b",
        r"\bhows?\s+it\s+going\b",
        r"\bhow\s+do\s+you\s+do\b",
        r"\bhow\s*r\s*u\b",
        r"\bwhat'?s\s+up\b",
        r"\bsup\b",
        r"\bwyd\b",
    ]
    return any(re.search(p, t) for p in patterns)

def is_thanks(text: str) -> bool:
    return re.search(r"\b(thanks|thank\s+you|thx|ty)\b", text, flags=re.IGNORECASE) is not None

def is_sorry(text: str) -> bool:
    return re.search(r"\b(sorry|my\s+bad|apologies)\b", text, flags=re.IGNORECASE) is not None

def is_who_are_you(text: str) -> bool:
    return re.search(r"\b(who\s+are\s+you|what\s+are\s+you)\b", text, flags=re.IGNORECASE) is not None

def is_what_can_you_do(text: str) -> bool:
    return re.search(r"\b(what\s+can\s+you\s+do|what\s+do\s+you\s+do)\b", text, flags=re.IGNORECASE) is not None

def probable_name(text: str) -> Optional[str]:
    t = text.strip()
    if not t:
        return None
    if len(t) > 40:
        return None
    # Only allow 1–3 alphabetic tokens; reject common sentence words
    if not re.fullmatch(r"[A-Za-z\-\' ]+", t):
        return None
    tokens = re.findall(r"[A-Za-z']+", t)
    if not (1 <= len(tokens) <= 3):
        return None
    STOP = {
        "i", "im", "i'm", "am", "you", "your", "with", "the", "a", "an", "and",
        "but", "ok", "okay", "yes", "no", "hello", "hi", "hey", "help",
        "support", "weather", "forecast", "fact", "joke", "sentiment"
    }
    for tok in tokens:
        if tok.lower() in STOP:
            return None
    letters_only = re.sub(r"[^A-Za-z]", "", t)
    if len(letters_only) < 3:
        return None
    return t.title()


def _sentiment_via_api(text: str) -> Optional[str]:
    if requests is None:
        return None

    def _normalize(label: str) -> str:
        l = label.strip().lower()
        if "neg" in l:
            return "Negative"
        if "pos" in l:
            return "Positive"
        if "neu" in l:
            return "Neutral"
        if l in {"0", "label_0"}:
            return "Negative"
        if l in {"1", "label_1"}:
            return "Positive"
        return label.capitalize()

    token = (os.environ.get("HF_API_TOKEN")
             or os.environ.get("HUGGINGFACE_API_TOKEN")
             or os.environ.get("HUGGINGFACEHUB_API_TOKEN"))

    models = [
        "cardiffnlp/twitter-roberta-base-sentiment-latest",
        "distilbert/distilbert-base-uncased-finetuned-sst-2-english",
    ]

    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    payload = {"inputs": text, "options": {"wait_for_model": True}}
    for mid in models:
        url = f"https://api-inference.huggingface.co/models/{mid}"
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=15)
            if r.status_code != 200:
                continue
            data = r.json()
            entries = None
            if isinstance(data, list):
                entries = data[0] if data and isinstance(data[0], list) else data
            if not entries:
                continue
            best = max(entries, key=lambda d: float(d.get("score", 0.0)))
            label = str(best.get("label", "")).strip()
            score = float(best.get("score", 0.0))
            return f"Sentiment: {_normalize(label)} ({score:.2f})"
        except Exception:
            continue

    return None


def analyze_sentiment(text: str) -> str:
    # Prefer the HTTP API to avoid local model downloads/prints
    res = _sentiment_via_api(text)
    if res is not None:
        return res
    # Fallback: very simple offline lexicon if API not available
    p_cnt, n_cnt, _ = _lexicon_counts(text)
    if p_cnt > n_cnt:
        return "Sentiment: POSITIVE (fallback)"
    if n_cnt > p_cnt:
        return "Sentiment: NEGATIVE (fallback)"
    return "Sentiment: NEUTRAL (fallback)"


def main():
    parser = argparse.ArgumentParser(description="Simple keyword chatbot")
    parser.add_argument(
        "--tts",
        action="store_true",
        help="Speak responses if pyttsx3 is installed",
    )
    args = parser.parse_args()

    tts_engine = None
    if args.tts and pyttsx3 is not None:
        try:
            tts_engine = pyttsx3.init()
        except Exception:
            tts_engine = None

    memory = load_memory()

    state = {
        "expecting_city": False,      
        "confirm_city": False,        
        "invite_name": memory.get("name") is None,
    }

    if memory.get("name"):
        say(f"Hello {memory['name']}! Type 'help' if you need me.", tts_engine)
    else:
        say("Hello! I'm a simple chatbot. What's your name?", tts_engine)

    while True:
        try:
            user = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            say("Goodbye!", tts_engine)
            break

        if not user:
            say("Please type something.", tts_engine)
            continue

        low = user.lower()

        # Exit must be exact to avoid accidental matches like 'ye'
        if has_any_word(low, ("bye", "goodbye", "quit", "exit")):
            say("Bye! Take care.", tts_engine)
            break

        if state["expecting_city"]:
            raw_city = user.strip()
            if raw_city:
                if low == "cancel":
                    state["expecting_city"] = False
                    say("Okay, canceled.", tts_engine)
                    continue
                if is_yes(low) or is_no(low):
                    say("Please type a city name.", tts_engine)
                    continue
                if match_keywords(low, ("help", "support", "hello", "hi", "hey", "weather", "forecast", "bye", "goodbye", "quit", "exit")) or is_sentiment_command(user):
                    say("Please type a city name, or say 'cancel' first.", tts_engine)
                    continue
                city = parse_city_any(raw_city)
                if not city:
                    say("That doesn't look like a city name. Please type a full city, e.g., 'Nazareth' or 'New York'.", tts_engine)
                    continue
                memory["last_city"] = city
                save_memory(memory)
                state["expecting_city"] = False
                say(get_weather_line(city), tts_engine)
            else:
                say("I didn't catch the city. Try again.", tts_engine)
            continue

        if state["confirm_city"]:
            ans = low
            if is_yes(ans): 
                city = memory.get("last_city")
                state["confirm_city"] = False
                if city:
                    say(get_weather_line(city), tts_engine)
                else:
                    say("I lost the city, please type it again.", tts_engine)
                    state["expecting_city"] = True
            elif is_no(ans):
                state["confirm_city"] = False
                say("Which city?", tts_engine)
                state["expecting_city"] = True
            else:
                candidate = parse_city_any(user)
                if not candidate:
                    last = memory.get("last_city")
                    if last:
                        say(f"That doesn't look like a city. Type 'yes' for {last} or give a full city name.", tts_engine)
                    else:
                        say("That doesn't look like a city. Please type a full city name.", tts_engine)
                    continue
                memory["last_city"] = candidate
                save_memory(memory)
                state["confirm_city"] = False
                say(get_weather_line(candidate), tts_engine)
            continue

        # Handle 'sentiment ...' early (before any name inference)
        if is_sentiment_command(user):
            txt = extract_sentiment_text(user)
            if not txt:
                say("Give me some text after 'sentiment'.", tts_engine)
            else:
                say(analyze_sentiment(txt), tts_engine)
            continue

        name = parse_name(user)
        if name:
            memory["name"] = name
            save_memory(memory)
            say(f"Nice to meet you, {name}.", tts_engine)
            continue

        if state.get("invite_name") and memory.get("name") is None:
            keywords = (
                "hello", "hi", "hey", "help", "support", "weather", "forecast",
                "fact", "joke", "bye", "goodbye", "quit", "exit", "sentiment"
            )
            if not match_keywords(low, keywords) and not is_sentiment_command(user):
                maybe = probable_name(user)
                if maybe:
                    memory["name"] = maybe
                    save_memory(memory)
                    say(f"Nice to meet you, {maybe}.", tts_engine)
                    state["invite_name"] = False
                    continue
                # Handle 'sentiment ...' early so greetings can't hijack it

        if is_help_intent(low):
            say(make_help(), tts_engine)
            continue

        # --- Small talk handlers ---
        # Daypart greetings (e.g., "good morning")
        dp = is_daypart_greeting(user)
        if dp:
            if dp == "night":
                say("Good night! 🌙", tts_engine)
            else:
                say(f"Good {dp}! 👋", tts_engine)
            continue

        # "how are you" / "what's up" (works with or without a greeting)
        if is_how_are_you(user):
            say("I'm doing well — ready to help. How can I assist you today?", tts_engine)
            continue

        # Thanks / apology
        if is_thanks(user):
            say("You're welcome!", tts_engine)
            continue
        if is_sorry(user):
            say("No worries.", tts_engine)
            continue

        # Identity / capabilities
        if is_who_are_you(user):
            say("I'm a simple keyword chatbot. I can greet you, fetch simple weather, tell jokes/facts, and analyze sentiment.", tts_engine)
            continue
        if is_what_can_you_do(user):
            say(make_help(), tts_engine)
            continue

        if is_greeting_intent(user):
            if memory["name"]:
                say(f"Hello {memory['name']}! How can I help you today?", tts_engine)
            else:
                say("Hello! How can I help you today?", tts_engine)
            continue

        if match_keywords(low, ("joke",)):
            if pyjokes is not None:
                try:
                    joke = pyjokes.get_joke()
                except Exception:
                    joke = "I tried to think of a joke, but it crashed."
                say(joke, tts_engine)
            else:
                say("Install 'pyjokes' to hear a programming joke.", tts_engine)
            continue

        if match_keywords(low, ("fact",)):
            say(pick_fact(), tts_engine)
            continue

        if match_keywords(low, ("weather", "forecast")):
            city = parse_city_any(user)
            if not city:
                last = memory.get("last_city")
                if last:
                    say(f"Do you want the weather for {last} again? Type 'yes' or give another city.", tts_engine)
                    state["confirm_city"] = True
                else:
                    say("Which city?", tts_engine)
                    state["expecting_city"] = True
            else:
                memory["last_city"] = city
                save_memory(memory)
                say(get_weather_line(city), tts_engine)
            continue

        if match_keywords(low, ("sad", "upset", "depressed", "down")):
            say("I'm sorry you're feeling that way. I'm here to chat.", tts_engine)
            continue
        if match_keywords(low, ("happy", "great", "awesome", "good")) and has_any_word(
            low, ("i am", "i'm", "feeling")
        ):
            say("Love to hear that!", tts_engine)
            continue

        if "what's my name" in low or "whats my name" in low:
            if memory["name"]:
                say(f"You told me your name is {memory['name']}.", tts_engine)
            else:
                say("I don't know yet. Tell me your name.", tts_engine)
            continue

        say("I'm sorry, I don't understand that.", tts_engine)


if __name__ == "__main__":
    main()
