#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Бульйон з курки · 350 мл · 55 грн.","1":"Борщ червоний · 350 мл · 55 грн.","2":"Бограч · 350 мл · 75 грн.","3":"Солянка · 350 мл · 75 грн.","4":"«Англійський» · 68 грн.","5":"«Грецький» · 90 грн.","6":"«Цезар» · 110 грн.","7":"«Морський» · мідії, оливки, лимон, салат, олія, 200 г · 190 грн.","8":"«Вітамінний» · капуста, морква, зелень, олія, 100 г · 45 грн.","9":"«Весняний» · 55 грн.","10":"Салат з крабовими паличками · 150 г · 68 грн.","11":"Корейська морква або крижалки · 100 г · 28 грн.","12":"Квашене асорті · 300 г · 85 грн.","13":"Овочеве асорті · 300 г · 110 грн.","14":"Оселедець з цибулею · 200 г · 89 грн.","15":"Сало з часником · 150 г · 70 грн.","16":"Сніданок «Чемпіона» · 70 грн.","17":"Сніданок «Рімені» · 90 грн.","18":"Налисники з сиром · 1 порц. · 75 грн.","19":"Сирники · 1 порц. · 70 грн.","20":"Комбо №1 · 160 грн.","21":"Комбо №2 · 160 грн.","22":"Комбо №3 · 140 грн.","23":"Комбо №4 · 150 грн.","24":"Комбо №5 · 290 грн.","25":"Комбо №6 · 165 грн.","26":"Комбо №7 · 160 грн.","27":"Комбо №8 · 195 грн.","28":"Комбо №9 · 155 грн.","29":"Комбо №10 · 190 грн.","30":"Грінки · 100 г · 32 грн.","31":"Хліб в асортименті · 1 шт. · 3 грн.","32":"Вершки · 1 порц. · 10 грн.","33":"Крильця в асортименті «Англійські», «Апетитні» · 100 г · 51 грн.","34":"Нагетси від «Шефа» · 200 г · 92 грн.","35":"Цибулеві кільця в паніровці · 50 г · 20 грн.","36":"Картопля Фрі · 100 г · 35 грн.","37":"Картопля Фрі фірмова + соус · 200/25 г · 75 грн.","38":"Картопля По-селянське · 200 г · 80 грн.","39":"Картопля «Смайлик» · 150 г · 80 грн.","40":"Стріпси · 200 г · 95 грн.","41":"Рибні палички · 150 г · 95 грн.","42":"Картопляно-сирні нагетси + соус · 100/25 г · 55 грн.","43":"Поп-корн курячий + соус · 100/25 г · 70 грн.","44":"Курячі шашлики · 300 г · 240 грн.","45":"Ковбаска гриль · 300 г · 240 грн.","46":"М'ясне асорті · 300 г · 155 грн.","47":"Сирне асорті · 300 г · 175 грн.","48":"Сир Філадельфія в паніровці + соус · 100/25 г · 85 грн.","49":"Сир Брі в паніровці + соус · 100/25 г · 90 грн.","50":"Сирні палички в клярі + соус · 100/25 г · 65 грн.","51":"Гаряча пательня з ковбасками · 1 150 г · 370 грн.","52":"Гаряча пательня з куркою · 1 150 г · 390 грн.","53":"Вареники по-домашньому в асортименті · 1 порц. · Уточнити в закладі","54":"Пельмені по-домашньому · 1 порц. · 75 грн.","55":"Канапе м'ясне / рибне · 1 шт. · 17 грн.","56":"Бургер · 75 грн.","57":"Fire-бургер · 75 грн.","58":"Fish-бургер · 75 грн.","59":"Дабл-Бургер · 85 грн.","60":"Бургер-Оскар · 99 грн.","61":"Бургер-Student · булочка, котлета, соус, сир · 55 грн.","62":"«Сокальський» · салат, сир, лечо, огірок, салямі, соус · 65 грн.","63":"«Селянський» · 65 грн.","64":"«Піпі-пірі» · курка, помідор, салат, сир, соус, перець чилі · 65 грн.","65":"«Май чікен» · салат, курка, помідор, огірок, гриби, соус · 65 грн.","66":"«З тунцем» · 70 грн.","67":"«Бандера» · 70 грн.","68":"«Прошуто» · 80 грн.","69":"«Ніжність» · вершки, малинове варення (в асортименті), пудра · 55 грн.","70":"«Шоколадний» · шоколад, пудра · 45 грн.","71":"Соус сирний · 25 г · 15 грн.","72":"Соус солодко-пікантний · 25 г · 15 грн.","73":"Соус барбекю (BBQ) · 25 г · 15 грн.","74":"Соус піпі-пірі · 25 г · 15 грн.","75":"Соус часниковий · 50 г · 15 грн.","76":"Кетчуп · 50 г · 15 грн.","77":"Гірчиця · 50 г · 15 грн.","78":"Сметана · 50 г · 15 грн.","79":"Майонез · 50 г · 15 грн.","80":"круасан + соус · 30 грн.","81":"сир · 22 грн.","82":"шинко · 25 грн.","83":"салямі · 25 грн.","84":"курка · 25 грн.","85":"тунець · 40 грн.","86":"помідор · 17 грн.","87":"огірок · 17 грн.","88":"огірок квашений · 17 грн.","89":"гриби мариновані · 17 грн.","90":"салат · 17 грн.","91":"цибуля · 17 грн.","92":"лимон · 17 грн.","93":"перець чилі · 17 грн.","94":"перець болгарський · 25 грн.","95":"Корейська морква · 17 грн.","96":"мідії · 45 грн.","97":"оселедець · 29 грн.","98":"кукурудза · 17 грн.","99":"банан · 17 грн.","100":"морозиво · 30 грн.","101":"прошуто · 60 грн.","102":"Сирники по-домашньому · Домашня випічка:, 1 порц. · 45 грн.","103":"Слойка з вишнею · Домашня випічка:, 1 порц. · 45 грн.","104":"П'яна вишня · Домашня випічка:, 1 порц. · 45 грн.","105":"Спартак · Домашня випічка:, 1 порц. · 45 грн.","106":"з фруктами · Бельгійська вафля:, 1 порц. · 65 грн.","107":"з морозивом · Бельгійська вафля:, 1 порц. · 65 грн.","108":"солона · Бельгійська вафля:, 1 порц. · 65 грн.","109":"Поливка в асортименті · 20 г · 8 грн.","110":"Ріжок для морозива · 1 шт · 4 грн.","111":"Бургер · 75","112":"Бургер+фрі · 110","113":"Бургер Оскар · 99","114":"Чікен Бургер · 85","115":"Овочевий Бургер · 75","116":"Фіш Бургер · 75","117":"Дабл Бургер · 85"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        if guests < 1 or guests > MAX_GUESTS or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        text = (
            "<b>Нове бронювання столика</b>\n"
            "%s\n\n"
            "Ім'я: %s\n"
            "Телефон: %s\n"
            "Дата: %s\n"
            "Час: %s\n"
            "Гостей: %s\n"
            "Коментар: %s"
        ) % tuple(html.escape(str(v)) for v in (SITE_NAME, name, phone, date, time_, guests, comment or "-"))
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
