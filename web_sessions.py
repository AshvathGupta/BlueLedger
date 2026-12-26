"""Encrypted, revocable sessions for the hosted application."""

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from cryptography.fernet import Fernet, InvalidToken

from studentvue import AuthenticationError, NoRedirect, StudentVue, VueError


class StoreError(Exception):
    """Session storage is unavailable."""


class RedisStore:
    """Upstash REST commands. All keys and values are sent over HTTPS."""

    def __init__(self, url, token):
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")):
            raise ValueError("Invalid Redis REST URL.")
        self.url = url.rstrip("/")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def command(self, *args):
        request = Request(self.url, data=json.dumps(args).encode(), method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"
        })
        try:
            with self.opener.open(request, timeout=6) as response:
                result = json.loads(response.read(2_000_000))
            if not isinstance(result, dict) or "error" in result or "result" not in result:
                raise ValueError()
            return result["result"]
        except (HTTPError, URLError, OSError, ValueError, UnicodeError):
            raise StoreError() from None

    def read(self, key):
        return self.command("GET", key)

    def write(self, key, value, ttl, existing=False):
        args = ["SET", key, value, "EX", max(1, int(ttl))]
        if existing:
            args.append("XX")
        return self.command(*args) == "OK"

    def delete(self, key):
        self.command("DEL", key)

    def acquire(self, key, owner, ttl):
        return self.command("SET", key, owner, "NX", "EX", ttl) == "OK"

    def release(self, key, owner):
        self.command("EVAL", "if redis.call('GET',KEYS[1]) == ARGV[1] then "
                     "return redis.call('DEL',KEYS[1]) end return 0", 1, key, owner)

    def increment(self, key, ttl):
        return int(self.command("EVAL", "local n=redis.call('INCR',KEYS[1]); "
                                "if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n",
                                1, key, ttl))

    def write_history(self, session_key, key, value, ttl):
        script = ("if redis.call('EXISTS',KEYS[1])==0 then return 0 end; "
                  "redis.call('SET',KEYS[2],ARGV[1],'EX',ARGV[2]); "
                  "redis.call('SADD',KEYS[3],KEYS[2]); redis.call('EXPIRE',KEYS[3],ARGV[2]); return 1")
        return self.command("EVAL", script, 3, session_key, key, session_key + ":history-index",
                            value, ttl) == 1

    def revoke_session(self, session_key):
        script = ("local keys=redis.call('SMEMBERS',KEYS[2]); "
                  "for _,k in ipairs(keys) do redis.call('DEL',k) end; "
                  "return redis.call('DEL',KEYS[1],KEYS[2])")
        self.command("EVAL", script, 2, session_key, session_key + ":history-index")


class MemoryStore:
    """Development and test storage. Never selected in production."""

    def __init__(self):
        self.values = {}
        self.history_keys = {}
        self.lock = threading.RLock()

    def _get(self, key):
        item = self.values.get(key)
        if item and item[1] <= time.time():
            del self.values[key]
            return None
        return item

    def read(self, key):
        with self.lock:
            item = self._get(key)
            return item[0] if item else None

    def write(self, key, value, ttl, existing=False):
        with self.lock:
            if existing and not self._get(key):
                return False
            self.values[key] = (value, time.time() + max(1, ttl))
            return True

    def delete(self, key):
        with self.lock:
            self.values.pop(key, None)

    def acquire(self, key, owner, ttl):
        with self.lock:
            if self._get(key):
                return False
            return self.write(key, owner, ttl)

    def release(self, key, owner):
        with self.lock:
            if self.read(key) == owner:
                self.delete(key)

    def increment(self, key, ttl):
        with self.lock:
            item = self._get(key)
            if item:
                self.values[key] = (int(item[0]) + 1, item[1])
            else:
                self.values[key] = (1, time.time() + ttl)
            return self.values[key][0]

    def write_history(self, session_key, key, value, ttl):
        with self.lock:
            if not self._get(session_key):
                return False
            self.write(key, value, ttl)
            self.history_keys.setdefault(session_key, set()).add(key)
            return True

    def revoke_session(self, session_key):
        with self.lock:
            for key in self.history_keys.pop(session_key, set()):
                self.delete(key)
            self.delete(session_key)


class Sessions:
    def __init__(self, store, key, origin):
        self.store = store
        self.cipher = Fernet(key)
        self.hash_key = hashlib.sha256(key.encode() if isinstance(key, str) else key).digest()
        self.origin = origin

    @staticmethod
    def session_key(sid):
        if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", sid):
            return None
        return "blueledger:session:" + hashlib.sha256(sid.encode()).hexdigest()

    def digest(self, value):
        return hmac.new(self.hash_key, value.encode(), hashlib.sha256).hexdigest()

    def seal(self, value):
        return self.cipher.encrypt(json.dumps(value, separators=(",", ":")).encode()).decode()

    def unseal(self, value):
        if not value:
            return None
        try:
            result = json.loads(self.cipher.decrypt(value.encode()))
            return result if isinstance(result, dict) else None
        except (InvalidToken, ValueError, TypeError, UnicodeError):
            return None

    def create(self, client, remember):
        sid = secrets.token_urlsafe(32)
        ttl = 30 * 86400 if remember else 12 * 3600
        history = getattr(client, "course_history", {})
        record = {"origin": self.origin, "access": client.access_token, "gpas": history.get("gpas", []),
                  "refresh": client.refresh_token, "history_key": client.history_key,
                  "expires": int(time.time()) + ttl}
        key = self.session_key(sid)
        self.store.write(key, self.seal(record), ttl)
        # Keep the full history out of the token record read on every gradebook request.
        try:
            if history and not self.store.write_history(key, key + ":courses", self.seal(history), ttl):
                raise StoreError()
        except StoreError:
            self.revoke(sid)
            raise
        return sid, ttl

    def course_history(self, sid):
        record = self.load(sid)
        if not record:
            raise AuthenticationError("Sign in to view course history.")
        history = self.unseal(self.store.read(self.session_key(sid) + ":courses"))
        if not history:
            history = {"gpas": record.get("gpas", []), "terms": [], "calculations": []}
        return history

    def load(self, sid):
        key = self.session_key(sid)
        record = self.unseal(self.store.read(key)) if key else None
        if (not record or record.get("origin") != self.origin
                or not isinstance(record.get("expires"), int) or record["expires"] <= time.time()):
            return None
        return record

    def save(self, sid, record):
        key = self.session_key(sid)
        ttl = record["expires"] - int(time.time())
        return bool(key and ttl > 0 and self.store.write(key, self.seal(record), ttl, existing=True))

    def revoke(self, sid):
        key = self.session_key(sid)
        if key:
            self.store.revoke_session(key)

    def client(self, sid):
        record = self.load(sid)
        if not record:
            raise AuthenticationError("Your session has expired. Please sign in again.")
        return SessionStudentVue(self, sid, record)

    def attach_history(self, sid, period, data):
        if not period and data["periods"]:
            period = data["periods"][0]["index"]
        key = self.session_key(sid) + ":history:" + self.digest(str(period))
        record = self.load(sid)
        if not record:
            raise AuthenticationError("Your session has expired. Please sign in again.")
        history = self.unseal(self.store.read(key)) or {}
        from datetime import datetime, timezone
        from dashboard import number
        day = datetime.now(timezone.utc).date().isoformat()
        for course in data["classes"]:
            points = history.setdefault(course["id"], {})
            grade = course["grades"].get(str(period), {})
            score = number(grade.get("score"))
            if score is not None and str(grade.get("grade", "")).upper() != "N/A":
                points[day] = score
            course["history"] = {str(period): points} if points else {}
        ttl = record["expires"] - int(time.time())
        if ttl > 0:
            self.store.write_history(self.session_key(sid), key, self.seal(history), ttl)
        return data


class SessionStudentVue(StudentVue):
    def __init__(self, sessions, sid, record):
        super().__init__(record["origin"])
        self.sessions, self.sid, self.record = sessions, sid, record
        self.access_token, self.refresh_token = record["access"], record.get("refresh")
        self.history_key = record.get("history_key")
        self.gpas = record.get("gpas", [])

    def _refresh(self):
        key = self.sessions.session_key(self.sid) + ":refresh"
        owner = secrets.token_urlsafe(16)
        deadline = time.monotonic() + 28
        while not self.sessions.store.acquire(key, owner, 40):
            latest = self.sessions.load(self.sid)
            if not latest:
                raise AuthenticationError("Your session has expired. Please sign in again.")
            if latest["access"] != self.access_token:
                self.access_token, self.refresh_token = latest["access"], latest.get("refresh")
                self.record = latest
                return
            if time.monotonic() >= deadline:
                raise VueError("Your session is being refreshed. Please try again.")
            time.sleep(0.2)
        try:
            latest = self.sessions.load(self.sid)
            if not latest:
                raise AuthenticationError("Your session has expired. Please sign in again.")
            if latest["access"] != self.access_token:
                self.access_token, self.refresh_token = latest["access"], latest.get("refresh")
                self.record = latest
                return
            super()._refresh()
            latest.update(access=self.access_token, refresh=self.refresh_token)
            if not self.sessions.save(self.sid, latest):
                raise AuthenticationError("Your session has expired. Please sign in again.")
            self.record = latest
        finally:
            self.sessions.store.release(key, owner)
