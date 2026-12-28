"""Questions the car cannot answer itself, without any paid service.

    a question  → web search → its ready answer, read aloud
                             → or the pages it found, put into one sentence
                               by Bielik on this computer
    small talk, or no internet → Bielik alone

* **Search**: Tavily (a search service made for programs; 1000 searches a
  month are free, without a payment card, so it cannot cost anything). The
  key is BCM_TAVILY_API_KEY; without one the keyless mode is used, which is
  limited per address. When it refuses, Polish Wikipedia is asked instead.
  Google closed its search API to new customers and DuckDuckGo has none.
* **Bielik** 1.5B (a Polish language model): ``llama-server`` on 127.0.0.1,
  installed by config/scripts/install-bielik.sh as bcm-bielik.service.
  Optional: when it does not answer, only ready answers are read.

A model this small states wrong facts with full certainty, so a question is
always searched first; "search when you do not know" would never search.

What leaves the car: the written question, nothing else. No recording.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional
from urllib.parse import urlencode

from src.assistant.gemini import spoken
from src.core.logger import get_logger
from src.core.notifications import clean_text

log = get_logger("assistant.chat")

TAVILY = "https://api.tavily.com/search"
WIKIPEDIA = "https://pl.wikipedia.org/w/api.php"
DEFAULT_PORT = 8093
_KEY_RE = re.compile(r"tvly-[A-Za-z0-9_\-]{10,120}")
SEARCH_TIMEOUT_S = 10.0
MODEL_TIMEOUT_S = 25.0
MAX_BODY = 512 * 1024
#: Characters of found text given to Bielik: reading 400 takes it a second.
PAGE_CHARS = 300
PAGES = 3
MAX_QUESTION = 200
MEMORY_S = 180.0

PROMPT = ("Jesteś Alfa, asystent głosowy w samochodzie Alfa Romeo 156. Odpowiadasz po polsku "
          "jednym lub dwoma krótkimi zdaniami, zwykłym tekstem. Nie sterujesz autem. "
          "Chętnie żartujesz i opowiadasz dowcipy. "
          "Jeśli nie znasz jakiegoś faktu, mówisz, że nie wiesz.")
FROM_TEXT = ("Tekst z internetu:\n{pages}\n\nPytanie: {question}\nOdpowiedz jednym krótkim zdaniem "
             "na podstawie tekstu. Jeśli tekst nie zawiera odpowiedzi, napisz: Nie wiem.")
#: The model alone claims any engine and any mileage; this is all it may use.
FROM_CAR = ("Dane z tego auta:\n{facts}\n\nPytanie: {question}\nOdpowiedz jednym krótkim zdaniem "
            "tylko na podstawie tych danych. Jeśli nie ma w nich odpowiedzi, napisz: Nie wiem.")
NOT_IN_CAR = "Tego nie mam w danych auta."
#: Never left to a model or a web page: both gave dangerous advice in tests
#: ("check the oil level, and if it is fine, stop the car").
WARNING_LIGHT = ("Przy czerwonej kontrolce, zwłaszcza oleju lub temperatury, zatrzymaj się "
                 "bezpiecznie i od razu wyłącz silnik. Resztę sprawdź w instrukcji auta.")
CANNOT = "Tego nie potrafię."
REFUSED = "Wyszukiwarka teraz nie odpowiada."
NO_ANSWER = "Nie znalazłem odpowiedzi."
OFFLINE = "Nie mam połączenia z internetem."

#: Small talk: the start of a sentence that is not worth a search.
_SMALL_TALK = ("cześć", "hej", "dzień dobry", "dobry wieczór", "jak się masz", "co u ciebie",
               "co słychać", "kim jesteś", "jak się nazywasz", "dzięki", "opowiedz dowcip",
               "opowiedz mi dowcip", "opowiedz żart", "opowiedz mi żart", "powiedz coś",
               "nudzi mi się", "pogadaj", "porozmawiaj")
#: Orders the car did not understand. Asked to open the window, the model
#: answered "Okno otwarte."
_ORDER = re.compile(r"(proszę )?(otwórz|zamknij|włącz|wyłącz|uruchom|ustaw|zadzwoń|dzwoń|wyślij|napisz|"
                    r"odblokuj|zablokuj|zapisz|skasuj|usuń|przypomnij|zmień|puść|zagraj|pokaż|zgaś|"
                    r"prowadź|nawiguj)\b")
#: Words that only make a question; Wikipedia searches better without them.
_QUESTION_WORDS = frozenset(
    "a co czy jak jaka jaki jakie ile kto kiedy gdzie w we z na o do jest są był była było to mi "
    "mnie coś się i dla od po opowiedz powiedz który która które którym proszę wiesz".split())


def _http(url: str, headers: dict, body: Optional[bytes], timeout: float) -> tuple[int, bytes]:
    """GET (``body`` None) or POST → ``(HTTP status, body)``; 0 = no answer."""
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (OSError, ValueError):
        return 0, b""


def is_question(text: Any) -> bool:
    """Does it open like something said to an assistant? Asked when "Alfa"
    itself was heard badly (noise), to tell it from talk in the car."""
    text = text.lower() if isinstance(text, str) else ""
    return text.startswith(_SMALL_TALK) or bool(re.match(
        r"(a )?(co|czy|jak|jaka|jaki|jakie|ile|kto|kiedy|gdzie|dlaczego|czemu|po co|"
        r"któr\w+|w który\w+|opowiedz|powiedz|wyjaśnij|znajdź|sprawdź|wyszukaj)\b", text))


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", ".")))


def is_polish(text: str) -> bool:
    """The voice is Polish; an English answer read by it is no answer."""
    words = set(re.findall(r"\w+", text.lower()))
    if words & {"the", "is", "was", "are", "of", "and"}:
        return False
    return len(words) <= 4 or bool(re.search(r"[ąćęłńóśźż]", text.lower())
                                   or words & {"jest", "to", "w", "na", "i", "z", "do", "nie"})


class Chat:
    """``http(url, headers, body, timeout)`` / ``clock`` are the test seams."""

    def __init__(self, config: Any, *, http: Callable[..., tuple[int, bytes]] = _http,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._http = http
        self._clock = clock
        self._search_on = config.get("voice_assistant.web_search.enabled", True) is not False
        key = config.get("voice_assistant.web_search.key", "")
        key = key.strip() if isinstance(key, str) else ""
        if key and not _KEY_RE.fullmatch(key):
            log.error("BCM_TAVILY_API_KEY does not look like a key — not used")
            key = ""
        self._key = key
        port = config.get("voice_assistant.bielik.port", DEFAULT_PORT)
        ok = isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535
        self._bielik_url = f"http://127.0.0.1:{port if ok else DEFAULT_PORT}/v1/chat/completions"
        self._bielik_on = config.get("voice_assistant.bielik.enabled", True) is not False
        self._last: Optional[tuple[str, str]] = None        # question, answer
        self._last_at = 0.0

    def ask(self, question: Any, facts: str = "") -> str:
        """The written question → a sentence to read aloud ('' = nobody could
        answer: no internet and no Bielik). ``facts``: what the car knows
        about itself; given, the answer comes only from there. Blocking,
        never raises."""
        question = clean_text(question if isinstance(question, str) else "", MAX_QUESTION)
        if not question:
            return ""
        if re.search(r"\b(kontrolk|lampk)", question.lower()):
            return WARNING_LIGHT
        if _ORDER.match(question.lower()):
            return CANNOT
        if facts:
            answer = self._bielik(FROM_CAR.format(facts=facts, question=question), alone=True)
            # Asked about the fuel it once said 19 litres with "34 litry" before
            # it: a number that the car did not give is not read aloud.
            if not answer or "nie wiem" in answer.lower() \
                    or not _numbers(answer) <= _numbers(facts):
                return NOT_IN_CAR
            return answer
        if self._clock() - self._last_at > MEMORY_S:
            self._last = None
        if not self._search_on or question.lower().startswith(_SMALL_TALK):
            answer = self._bielik(question)
        else:
            answer = self._look_up(question)
        if answer:
            self._last, self._last_at = (question, answer), self._clock()
        return answer

    def _look_up(self, question: str) -> str:
        answer, pages = self._tavily(question)
        if answer and is_polish(answer):
            return answer
        if pages is None:
            pages = self._wikipedia(question)
        if pages is None:                               # no internet at all
            return self._bielik(question) or OFFLINE
        if pages == [REFUSED]:
            return REFUSED
        if answer:                                      # in English: the facts are there
            pages.insert(0, answer)
        if not pages:
            return NO_ANSWER
        text = "\n".join(p[:PAGE_CHARS] for p in pages[:PAGES])
        return self._bielik(FROM_TEXT.format(pages=text, question=question), alone=True) or NO_ANSWER

    # ── search ────────────────────────────────────────────────────────────

    def _tavily(self, question: str) -> tuple[str, Optional[list[str]]]:
        """``(ready answer, found texts)``; texts None = it did not work."""
        headers = {"Content-Type": "application/json"}
        headers.update({"Authorization": f"Bearer {self._key}"} if self._key
                       else {"X-Tavily-Access-Mode": "keyless"})
        body = json.dumps({"query": question, "include_answer": "basic", "search_depth": "basic",
                           "max_results": PAGES, "country": "poland", "language": "pl",
                           "safe_search": True}).encode()
        status, raw = self._http(TAVILY, headers, body, SEARCH_TIMEOUT_S)
        if status != 200:
            log.warning("Tavily: HTTP %s (%s)", status or "no answer",
                        "key" if self._key else "keyless")
            return "", None
        try:
            data = json.loads(raw)
            texts = [clean_text(r.get("content") or "", PAGE_CHARS)
                     for r in data.get("results") or [] if isinstance(r, dict)]
            return spoken(data.get("answer")), [t for t in texts if t]
        except (ValueError, AttributeError, TypeError):
            return "", None

    def _wikipedia(self, question: str) -> Optional[list[str]]:
        words = [w for w in question.lower().split() if w not in _QUESTION_WORDS]
        params = {"action": "query", "format": "json", "generator": "search", "gsrlimit": PAGES,
                  "gsrsearch": " ".join(words) or question, "prop": "extracts", "exintro": 1,
                  "explaintext": 1, "exlimit": PAGES, "exchars": PAGE_CHARS + 100}
        status, raw = self._http(f"{WIKIPEDIA}?{urlencode(params)}",
                                 {"User-Agent": "bcm-headunit/1.0"}, None, SEARCH_TIMEOUT_S)
        if status != 200:
            log.warning("Wikipedia: HTTP %s", status or "no answer")
            return [REFUSED] if status else None
        try:
            pages = json.loads(raw).get("query", {}).get("pages", {}).values()
            found = sorted((p for p in pages if p.get("extract")), key=lambda p: p.get("index", 99))
            # "Lizbona (port. Lisboa, wym. …) – stolica": the brackets only cost time.
            return [clean_text(re.sub(r"\s*\([^)]*\)", "", p["extract"]), PAGE_CHARS) for p in found]
        except (ValueError, AttributeError, TypeError):
            return []

    # ── Bielik ────────────────────────────────────────────────────────────

    def _bielik(self, text: str, alone: bool = False) -> str:
        """One answer from the local model; '' = it is not running. ``alone``
        = without the previous exchange (the question brings its own text)."""
        if not self._bielik_on:
            return ""
        messages = [{"role": "system", "content": PROMPT}]
        if self._last and not alone:
            messages += [{"role": "user", "content": self._last[0]},
                         {"role": "assistant", "content": self._last[1]}]
        messages.append({"role": "user", "content": text})
        body = json.dumps({"messages": messages, "max_tokens": 80, "temperature": 0.2}).encode()
        status, raw = self._http(self._bielik_url, {"Content-Type": "application/json"},
                                 body, MODEL_TIMEOUT_S)
        if status != 200:
            log.info("Bielik does not answer (HTTP %s)", status or "-")
            return ""
        try:
            choice = json.loads(raw)["choices"][0]
            answer = spoken(choice["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError):
            return ""
        if choice.get("finish_reason") == "length":     # cut: keep whole sentences
            whole = re.match(r".*[.!?](?=\s|$)", answer)          # not at "1.9"
            answer = whole.group(0) if whole else answer
        return answer.strip(' "„”')
