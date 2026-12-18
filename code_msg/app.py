import json
import re
from base64 import b64decode, b64encode
from datetime import date
from pathlib import Path
from secrets import token_urlsafe
from string import punctuation
from threading import Lock
from time import monotonic
from urllib.request import urlopen

from flask import Flask, Response, abort, g, redirect, render_template, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

from models import Browser, Chat, Message, User, db

folder = Path(__file__).resolve().parent
app = Flask(__name__, template_folder=".", static_folder=None, instance_path=str(folder))
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///messenger.db"
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024
db.init_app(app)

with app.app_context():
    db.create_all()


@app.before_request
def current_user():
    if request.endpoint == "logo":
        return

    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and origin != request.host_url.rstrip("/"):
        abort(403)

    token = request.cookies.get("notsteal")
    g.browser = db.session.get(Browser, token) if token else None
    g.user = g.browser.active if g.browser else None

    if not g.user and request.endpoint == "feed":
        abort(401)
    if not g.user and request.endpoint not in ("home", "auth", "choose"):
        return redirect("/")


@app.after_request
def no_cache(response):
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/logo.png")
def logo():
    return send_file(folder / "logo.png", max_age=3600)


@app.get("/")
def home():
    if not g.browser or not g.browser.accounts:
        return redirect("/register")
    if len(g.browser.accounts) == 1:
        g.browser.active = g.browser.accounts[0]
        db.session.commit()
        return redirect("/messenger")
    return render_template("accounts.html", accounts=g.browser.accounts)


@app.post("/choose/<int:user_id>")
def choose(user_id):
    user = db.session.get(User, user_id)
    if not g.browser or user not in g.browser.accounts:
        abort(403)
    g.browser.active = user
    db.session.commit()
    return redirect("/messenger")


@app.route("/register", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def auth():
    register = request.path == "/register"
    if request.method == "GET":
        return render_template("auth.html", register=register)

    name = request.form["username"].strip()
    password = request.form["password"]
    user = User.query.filter_by(username=name).first()
    error = ""

    if register:
        if not re.fullmatch("[a-zA-Z]+", name):
            error = "В логине можно использовать только английские буквы."
        elif user:
            error = "Этот логин уже занят."
        elif len(password) < 8 or not any(c.isupper() for c in password):
            error = "Нужно хотя бы 8 символов и одна заглавная буква."
        elif not any(c in punctuation for c in password):
            error = "Добавьте в пароль спецсимвол, например ! или #."
        else:
            user = User(username=name, password_hash=generate_password_hash(password))
            db.session.add(user)
    elif not user or not check_password_hash(user.password_hash, password):
        error = "Неверный логин или пароль."

    if error:
        return render_template("auth.html", register=register, error=error)

    browser = g.browser
    if not browser:
        browser = Browser(token=token_urlsafe(32))
        db.session.add(browser)
    if user not in browser.accounts:
        browser.accounts.append(user)
    browser.active = user
    db.session.commit()

    response = redirect("/messenger")
    response.set_cookie("notsteal", browser.token, max_age=31536000, httponly=True, samesite="Lax")
    return response


@app.post("/add")
def add_account():
    g.browser.active = None
    db.session.commit()
    return redirect("/register")


@app.post("/logout")
def logout():
    response = redirect("/")
    g.browser.accounts.remove(g.user)
    g.browser.active = None
    if not g.browser.accounts:
        db.session.delete(g.browser)
        response.delete_cookie("notsteal")
    db.session.commit()
    return response


def page(chat=None, error=""):
    return render_template("index.html", user=g.user, chat=chat, error=error, today=date.today())

# АПИ ТУТ
weather_url = ("https://api.open-meteo.com/v1/forecast?latitude=54.735&longitude=55.958"
               "&current=temperature_2m,weather_code")
weather_names = {
    0: "ясно", 1: "малооблачно", 2: "переменная облачность", 3: "пасмурно",
    45: "туман", 48: "туман с изморозью", 51: "морось", 53: "морось", 55: "морось",
    56: "ледяная морось", 57: "ледяная морось", 61: "небольшой дождь", 63: "дождь",
    65: "сильный дождь", 66: "ледяной дождь", 67: "ледяной дождь",
    71: "небольшой снег", 73: "снег", 75: "сильный снег", 77: "снежные зёрна",
    80: "ливень", 81: "ливень", 82: "сильный ливень", 85: "снегопад", 86: "снегопад",
    95: "гроза", 96: "гроза с градом", 97: "сильная гроза", 99: "гроза с градом"
}
weather_lock = Lock()
weather_text = ""
next_update = 0


@app.get("/weather")
def weather():
    global weather_text, next_update
    with weather_lock:
        if monotonic() >= next_update:
            try:
                with urlopen(weather_url, timeout=4) as response:
                    current = json.load(response)["current"]
                temperature = round(current["temperature_2m"])
                description = weather_names.get(current["weather_code"], "")
                weather_text = f"{temperature} °C"
                if description:
                    weather_text += ", " + description
                next_update = monotonic() + 600
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                weather_text = "погода недоступна"
                next_update = monotonic() + 60
        return {"text": weather_text}


@app.get("/messenger")
def messenger():
    return page()


@app.errorhandler(413)
def file_too_large(error):
    return "Файл слишком большой. Выберите аватарку до 2 МБ.", 413


@app.post("/profile")
def profile():
    birthday = request.form["birthday"]
    try:
        birthday = date.fromisoformat(birthday) if birthday else None
    except ValueError:
        return page(error="Проверьте дату рождения.")
    if birthday and birthday > date.today():
        return page(error="Дата рождения не может быть в будущем.")

    avatar = request.files.get("avatar")
    if avatar:
        data = avatar.read()
        if len(data) > 2 * 1024 * 1024:
            return page(error="Аватарка должна быть не больше 2 МБ.")
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            kind = "png"
        elif data.startswith(b"\xff\xd8\xff"):
            kind = "jpeg"
        else:
            return page(error="Выберите изображение PNG или JPEG.")
        g.user.avatar = "data:image/" + kind + ";base64," + b64encode(data).decode()

    g.user.birthday = birthday
    db.session.commit()
    return redirect("/messenger")


@app.post("/find")
def find():
    name = request.form["username"].strip()
    friend = User.query.filter_by(username=name).first()
    if not friend or friend == g.user:
        return page(error="Собеседник не найден. Введите его логин целиком.")

    for chat in g.user.chats:
        if not chat.name and friend in chat.members:
            return redirect(f"/chat/{chat.id}")

    chat = Chat(members=[g.user, friend])
    db.session.add(chat)
    db.session.commit()
    return redirect(f"/chat/{chat.id}")


@app.post("/group")
def group():
    name = request.form["name"].strip()
    members = [g.user]
    for login in request.form["members"].split(","):
        login = login.strip()
        if not login:
            continue
        member = User.query.filter_by(username=login).first()
        if not member:
            return page(error=f"Пользователь {login} не найден.")
        if member not in members:
            members.append(member)

    if not name or len(members) < 2:
        return page(error="Укажите название и хотя бы одного другого участника.")
    chat = Chat(name=name, members=members)
    db.session.add(chat)
    db.session.commit()
    return redirect(f"/chat/{chat.id}")


def get_chat(chat_id):
    chat = db.session.get(Chat, chat_id)
    if not chat or g.user not in chat.members:
        abort(403)
    return chat


@app.get("/chat/<int:chat_id>")
def open_chat(chat_id):
    return page(get_chat(chat_id))


@app.get("/avatar/<int:chat_id>")
def avatar(chat_id):
    friend = get_chat(chat_id).partner(g.user)
    if not friend or not friend.avatar:
        abort(404)
    header, data = friend.avatar.split(",", 1)
    kind = "image/png" if "image/png" in header else "image/jpeg"
    return Response(b64decode(data), mimetype=kind, headers={"Cache-Control": "private, max-age=86400"})


@app.route("/feed/<int:user_id>/<int:chat_id>", methods=["GET", "POST"])
def feed(user_id, chat_id):
    if user_id != g.user.id:
        abort(401)
    chat = get_chat(chat_id) if chat_id else None

    if request.method == "POST":
        if not chat:
            abort(400)
        if "delete" in request.form:
            message = db.session.get(Message, request.form["delete"])
            if not message or message.chat_id != chat.id or message.author != g.user:
                abort(403)
            db.session.delete(message)
        else:
            text = request.form["text"].strip()
            if not text:
                abort(400)
            db.session.add(Message(chat_id=chat.id, author=g.user, text=text))
        db.session.commit()

    messages = []
    if chat:
        messages = Message.query.filter_by(chat_id=chat.id).order_by(Message.id).all()
    return render_template("index.html", feed=True, user=g.user, chat=chat, messages=messages)


if __name__ == "__main__":
    app.run()
