from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import deferred

db = SQLAlchemy()

chat_members = db.Table(
    "chat_members",
    db.Column("chat_id", db.Integer, db.ForeignKey("chat.id"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True)
)

saved_accounts = db.Table(
    "saved_accounts",
    db.Column("token", db.String, db.ForeignKey("browser.token"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True)
)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(collation="NOCASE"), unique=True, nullable=False)
    password_hash = db.Column(db.String, nullable=False)
    birthday = db.Column(db.Date)
    avatar = deferred(db.Column(db.Text))


class Browser(db.Model):
    token = db.Column(db.String, primary_key=True)
    active_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    active = db.relationship(User)
    accounts = db.relationship(User, secondary=saved_accounts)


class Chat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String)
    members = db.relationship(User, secondary=chat_members, backref="chats")

    def partner(self, user):
        if self.name:
            return None
        for member in self.members:
            if member != user:
                return member

    def title(self, user):
        return self.name or self.partner(user).username

    def avatar_url(self, user):
        friend = self.partner(user)
        if friend and friend.avatar:
            return f"/avatar/{self.id}?v={hash(friend.avatar)}"


class Message(db.Model):
    __table_args__ = {"sqlite_autoincrement": True}

    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.Integer, db.ForeignKey("chat.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    author = db.relationship(User)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
