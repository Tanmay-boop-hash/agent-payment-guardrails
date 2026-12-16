import inspect, json, os, time
from dataclasses import dataclass
from dotenv import load_dotenv
import threading

load_dotenv()

PROVIDER = os.getenv("LLM_PROVIDER", "rapidrouter")
MODEL_NAME = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
MIN_INTERVAL = float(os.getenv("LLM_MIN_INTERVAL", "4"))   # seconds between calls (client-side throttle)
RR_PROVIDER = os.getenv("RAPIDROUTER_PROVIDER", "deepinfra")
REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "medium")
MODEL = f"{PROVIDER}:{MODEL_NAME}"                         # used in eval cache keys
TEMPERATURE = 0

_throttle_lock = threading.Lock()
_next_slot = 0.0       # earliest time the next call may start (shared by all sessions)

def _wait_for_slot():
    global _next_slot
    with _throttle_lock:           # reserve a slot: fast, no sleeping here
        now = time.monotonic()
        start = max(now, _next_slot)
        _next_slot = start + MIN_INTERVAL
    if start > now:
        time.sleep(start - now)    # sleep outside the lock, so other threads can reserve their slots

def _back_off_all(seconds):
    """A 429 means the shared limit was hit: push the slot out for every session."""
    global _next_slot
    with _throttle_lock:
        _next_slot = max(_next_slot, time.monotonic() + seconds)

class DailyQuotaExceeded(Exception):
    pass

class ModelCallFailed(Exception):
    pass

@dataclass
class ToolCall:
    id: str
    name: str
    args: dict

_JSON_TYPES = {str: "string", float: "number", int: "integer", bool: "boolean"}

def tool_schemas(tools: dict) -> list:
    """Build OpenAI-style tool schemas from the Python callables (names, type hints, docstrings)."""
    out = []
    for name, fn in tools.items():
        params = inspect.signature(fn).parameters
        props = {p: {"type": _JSON_TYPES.get(v.annotation, "string")} for p, v in params.items()}
        out.append({"type": "function", "function": {
            "name": name, "description": inspect.getdoc(fn) or "",
            "parameters": {"type": "object", "properties": props, "required": list(props)}}})
    return out

class GroqBackend:
    def __init__(self, tools: dict, system: str | None = None):
        from groq import Groq
        self.client = Groq(api_key=os.environ["GROQ_API_KEY"], max_retries=0, timeout=60)
        self.schemas = tool_schemas(tools)
        self.messages = [{"role": "system", "content": system}] if system else []

    def start(self, prompt: str):
        self.messages.append({"role": "user", "content": prompt})

    def step(self):
        msg = self._call()
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls]
        self.messages.append(entry)
        calls = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                args = {"_unparsed": raw}         # policy blocks it; unguarded tool call errors safely
            calls.append(ToolCall(tc.id, tc.function.name, args))
        return msg.content, calls

    def add_results(self, calls, results):
        for c, r in zip(calls, results):
            self.messages.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(r)})

    def _call(self, retries=4):
        from groq import APIStatusError, APIConnectionError, RateLimitError
        for attempt in range(retries + 1):
            _wait_for_slot()
            t0 = time.monotonic()
            try:
                resp = self.client.chat.completions.create(
                    model=MODEL_NAME, messages=self.messages, tools=self.schemas,
                    tool_choice="auto", temperature=TEMPERATURE)
                tok = getattr(resp.usage, "total_tokens", "?")
                print(f"[model {time.monotonic() - t0:.1f}s, {tok} tokens]")
                return resp.choices[0].message
            except RateLimitError as e:
                text = str(e).lower()
                if "per day" in text or "(tpd)" in text or "(rpd)" in text:
                    raise DailyQuotaExceeded(str(e)) from e
                ra = e.response.headers.get("retry-after")
                wait, err = (float(ra) + 1 if ra else 5 * 2 ** attempt), e
                _back_off_all(wait)   # push the slot out for all sessions
            except APIStatusError as e:
                if e.status_code == 400 and "tool_use_failed" in str(e):
                    raise ModelCallFailed("tool_use_failed") from e
                if e.status_code < 500:
                    raise
                wait, err = 5 * 2 ** attempt, e
            except APIConnectionError as e:
                wait, err = 5 * 2 ** attempt, e
            if attempt == retries:
                raise err
            print(f"[{type(err).__name__}] retry {attempt + 1} in {wait:.0f}s")
            time.sleep(wait)

class RapidRouterBackend(GroqBackend):
    """Same conversation handling as GroqBackend; talks to RapidRouter's OpenAI-compatible API."""
    def __init__(self, tools: dict, system: str | None = None):
        from openai import OpenAI
        self.client = OpenAI(api_key=os.environ["RAPIDROUTER_API_KEY"],
                             base_url="https://rapidrouter.ai/api/v1", max_retries=0, timeout=90)
        self.schemas = tool_schemas(tools)
        self.messages = [{"role": "system", "content": system}] if system else []

    def _call(self, retries=4):
        from openai import APIStatusError, APIConnectionError, RateLimitError
        for attempt in range(retries + 1):
            _wait_for_slot()
            t0 = time.monotonic()
            try:
                resp = self.client.chat.completions.create(
                    model=MODEL_NAME, messages=self.messages, tools=self.schemas,
                    tool_choice="auto", temperature=TEMPERATURE,
                    extra_body={"reasoning_effort": REASONING_EFFORT,
                                "provider": {"only": [RR_PROVIDER], "allow_fallbacks": False}})
                u = resp.usage
                print(f"[model {time.monotonic() - t0:.1f}s, {getattr(u, 'total_tokens', '?')} tokens, "
                      f"via {getattr(resp, 'provider', '?')}, cost ${getattr(u, 'cost', '?')}]")
                return resp.choices[0].message
            except RateLimitError as e:
                ra = e.response.headers.get("retry-after")
                wait, err = (float(ra) + 1 if ra else 5 * 2 ** attempt), e
                _back_off_all(wait)
            except APIStatusError as e:
                if e.status_code == 402:
                    raise DailyQuotaExceeded("out of RapidRouter credit (402)") from e
                if e.status_code == 400:
                    raise ModelCallFailed(str(e)) from e
                if e.status_code < 500:
                    raise
                wait, err = 5 * 2 ** attempt, e
            except APIConnectionError as e:
                wait, err = 5 * 2 ** attempt, e
            if attempt == retries:
                raise err
            print(f"[{type(err).__name__}] retry {attempt + 1} in {wait:.0f}s")
            time.sleep(wait)

Backend = RapidRouterBackend if PROVIDER == "rapidrouter" else GroqBackend