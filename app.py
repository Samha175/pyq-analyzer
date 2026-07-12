import os
import re
import secrets
from datetime import datetime

from flask import Flask, render_template, request, redirect, url_for, flash, abort
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)
from flask_wtf import CSRFProtect

import pdfplumber
from PyPDF2 import PdfReader

app = Flask(__name__)

# ================= CONFIG =================

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {".pdf", ".txt"}
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20 MB total request size cap

# Secret key: set SECRET_KEY as an environment variable in production.
# Falling back to a random key means sessions/logins reset every restart -
# fine for local dev, NOT fine for a real deployment.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", secrets.token_hex(32))

# Database (SQLite file stored alongside app.py)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///users.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# Session cookie hardening
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Turn this on once the site is served over HTTPS in production:
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV") == "production"

db = SQLAlchemy(app)
csrf = CSRFProtect(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to continue."
login_manager.login_message_category = "info"


def allowed_file(filename):
    ext = os.path.splitext(filename)[1].lower()
    return ext in ALLOWED_EXTENSIONS


# ================= USER MODEL =================

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


with app.app_context():
    db.create_all()


# ================= VALIDATION HELPERS =================

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_registration(username, email, password, confirm_password):
    errors = []

    if not USERNAME_RE.match(username or ""):
        errors.append("Username must be 3-30 characters and contain only letters, numbers, or underscores.")

    if not EMAIL_RE.match(email or ""):
        errors.append("Please enter a valid email address.")

    if not password or len(password) < 8:
        errors.append("Password must be at least 8 characters long.")

    if password != confirm_password:
        errors.append("Passwords do not match.")

    return errors


# ================= WORD LISTS (unchanged from analyzer) =================

VERBS = {
    "what","explain","define","describe","how","why",
    "compare","differentiate","list","discuss","state","give","write"
}

STOP_WORDS = {
    "is","the","a","an","or","in","of","and","to","are","will","can","be",
    "does","do","with","for","on","by","as","from","at","this","that"
}

IGNORE_LINES = [
    "part a","part b","part c","part d",
    "answer all","answer any",
    "max marks","duration","course code","university",
    "reg no","name","semester","examination","page"
]

# ================= CLEAN =================

def normalize(text):
    text = text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

def clean_doubled_text(text):
    if not text: return text

    def fix_word(w):
        if len(w) < 4: return w
        doubled_pairs = 0
        for i in range(0, len(w) - 1, 2):
            if w[i].lower() == w[i+1].lower():
                doubled_pairs += 1

        if doubled_pairs >= len(w) // 4 and len(w) > 5:
            fixed = ""
            i = 0
            while i < len(w):
                fixed += w[i]
                if i + 1 < len(w) and w[i].lower() == w[i+1].lower():
                    i += 2
                else:
                    i += 1
            return fixed
        return w

    return " ".join([fix_word(w) for w in text.split()])

def clean_question(q):
    q = clean_doubled_text(q)
    q = re.sub(r'^\d+[\.\)]?\s*[a-z]?\)?\s*', '', q)
    q = re.sub(r'\(\d+\)', '', q)
    q = re.sub(r'page\s*\d+.*', '', q, flags=re.IGNORECASE)
    q = re.sub(r'\*+', '', q)
    q = re.sub(r'\s+', ' ', q)
    return q.strip().capitalize()

# ================= KEYWORDS =================

def extract_keywords(q):
    words = normalize(q).split()
    return set([
        w for w in words
        if w not in STOP_WORDS and w not in VERBS and len(w) >= 3
    ])

# ================= SIMILARITY =================

def similarity(q1, q2):
    k1 = extract_keywords(q1)
    k2 = extract_keywords(q2)

    if not k1 or not k2:
        return 0

    common = k1 & k2
    union = k1 | k2
    jaccard = len(common) / len(union)

    if jaccard >= 0.7:
        return 1.0

    overlap_shorter = len(common) / min(len(k1), len(k2))
    if len(common) >= 2 and overlap_shorter >= 0.8:
        return 0.9

    if len(common) >= 3 and jaccard >= 0.4:
        return 0.85

    return 0

# ================= QUESTION EXTRACTION =================

def extract_questions(text):
    text = re.sub(r'\s+', ' ', text)
    parts = re.split(r'(?=\d+\.)|(?=\b\d+\s)', text)
    questions = []

    for part in parts:
        part = part.strip()
        if not part or any(x in part.lower() for x in IGNORE_LINES):
            continue

        part = re.sub(r'^\d+[\.\)]?\s*', '', part)

        sub_parts = re.split(
            r'(?=[a-z]\))|(?=\bwhat\b|\bexplain\b|\bdefine\b|\bdescribe\b|\bcompare\b|\blist\b)',
            part,
            flags=re.IGNORECASE
        )

        current_q = ""
        for sub in sub_parts:
            sub = sub.strip()
            if not sub: continue

            if current_q and (len(sub) < 25 or re.search(r'(following|:)\s*$', current_q, re.I)):
                current_q += " " + sub
            else:
                if current_q:
                    if len(current_q) > 20 and any(v in current_q.lower() for v in VERBS):
                        questions.append(current_q)
                current_q = sub

        if current_q and len(current_q) > 20 and any(v in current_q.lower() for v in VERBS):
            questions.append(current_q)

    return questions

# ================= FILE READING =================

def extract_text_from_pdf(path):
    text = ""
    try:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text += t + "\n"
    except Exception:
        try:
            reader = PdfReader(path)
            for page in reader.pages:
                t = page.extract_text()
                if t:
                    text += t + "\n"
        except Exception:
            pass
    return text

def extract_text_from_txt(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

# ================= AUTH ROUTES =================

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = validate_registration(username, email, password, confirm_password)

        if not errors:
            if User.query.filter_by(username=username).first():
                errors.append("That username is already taken.")
            if User.query.filter_by(email=email).first():
                errors.append("An account with that email already exists.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("register.html", username=username, email=email)

        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        flash("Account created. You can log in now.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(username=username).first()

        # Same generic message whether the username doesn't exist or the
        # password is wrong - this avoids revealing which usernames exist.
        if not user or not user.check_password(password):
            flash("Invalid username or password.", "error")
            return render_template("login.html", username=username)

        login_user(user)
        flash(f"Welcome back, {user.username}!", "success")
        return redirect(url_for("home"))

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You've been logged out.", "info")
    return redirect(url_for("login"))


# ================= APP ROUTES =================

@app.route("/")
@login_required
def home():
    return render_template("upload.html")

@app.route("/analyze", methods=["POST"])
@login_required
def analyze():
    files = request.files.getlist("files")
    all_questions = []
    saved_paths = []

    try:
        for file in files:
            if not file.filename:
                continue

            if not allowed_file(file.filename):
                continue

            safe_name = secure_filename(file.filename)
            if not safe_name:
                continue

            path = os.path.join(UPLOAD_FOLDER, safe_name)

            if not os.path.abspath(path).startswith(os.path.abspath(UPLOAD_FOLDER)):
                abort(400)

            file.save(path)
            saved_paths.append(path)

            if safe_name.lower().endswith(".pdf"):
                text = extract_text_from_pdf(path)
            else:
                text = extract_text_from_txt(path)

            text = clean_doubled_text(text)
            questions = extract_questions(text)

            for q in questions:
                all_questions.append((safe_name, q))

        if not all_questions:
            return render_template("result.html", message="No questions found")

        groups = []
        sources = []
        grouped_q = []

        for file_name, q in all_questions:
            matched = False
            for i, rep in enumerate(groups):
                if similarity(q, rep) >= 0.8:
                    sources[i].add(file_name)
                    grouped_q[i].append(q)
                    matched = True
                    break

            if not matched:
                groups.append(q)
                sources.append({file_name})
                grouped_q.append([q])

        results = []
        for i in range(len(groups)):
            qs = grouped_q[i]
            main_q = clean_question(min(qs, key=len))
            variations = list(set([clean_question(q) for q in qs]))

            results.append({
                "main": main_q,
                "file_count": len(sources[i]),
                "total_count": len(qs),
                "variations": variations,
                "papers": list(sources[i])
            })

        results.sort(key=lambda x: -x["file_count"])

        labels = [r["main"][:40] for r in results[:10]]
        counts = [r["file_count"] for r in results[:10]]

        return render_template("result.html", results=results, labels=labels, counts=counts)

    finally:
        for p in saved_paths:
            try:
                os.remove(p)
            except OSError:
                pass

if __name__ == "__main__":
    app.run(debug=False)