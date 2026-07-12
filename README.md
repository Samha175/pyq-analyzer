# 📊 PYQ Analyzer — Previous Year Question Paper Analyzer

Upload previous year exam papers (PDF or TXT) and instantly see which questions repeat most often across them — helping students prioritize what to study.

## Features

- 📈 Detects repeated/similar questions across multiple uploaded papers
- 🎯 Groups near-duplicate questions (different wording, same topic) using keyword-overlap similarity
- 📊 Ranks questions by how many papers they appear in
- 🔐 User accounts with secure login/registration (hashed passwords, CSRF-protected forms)
- ✅ Supports `.pdf` and `.txt` files

## Tech Stack

- **Backend:** Flask (Python)
- **Auth:** Flask-Login, Flask-SQLAlchemy (SQLite), Flask-WTF (CSRF protection)
- **PDF parsing:** pdfplumber, PyPDF2
- **Frontend:** HTML, CSS, vanilla JavaScript (no framework)

## Project Structure

```
pyq_analyzer/
├── app.py                 # Flask app, routes, auth, question-matching logic
├── requirements.txt
├── uploads/                # Temporary storage during analysis (auto-cleared)
├── templates/
│   ├── login.html
│   ├── register.html
│   ├── upload.html
│   └── result.html
└── static/
    ├── style.css
    ├── result.css
    └── auth.css
```

## Setup & Running Locally

1. **Clone the repo**
   ```bash
   git clone <your-repo-url>
   cd pyq_analyzer
   ```

2. **Create a virtual environment** (recommended)
   ```bash
   python -m venv venv
   venv\Scripts\activate       # Windows
   source venv/bin/activate    # macOS/Linux
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set a secret key** (required for sessions/login to work reliably)
   ```bash
   set SECRET_KEY=your-own-random-string     # Windows (cmd)
   $env:SECRET_KEY="your-own-random-string"  # Windows (PowerShell)
   export SECRET_KEY=your-own-random-string  # macOS/Linux
   ```

5. **Run the app**
   ```bash
   flask --app app run --debug
   ```

6. Open **http://127.0.0.1:5000** in your browser.

7. Register an account, then log in to start uploading papers.

## How It Works

1. Upload 2–5 question papers (PDF or TXT)
2. The app extracts text and identifies individual questions
3. Questions are compared using keyword overlap to group similar/repeated ones, even if worded differently
4. Results are ranked by how many unique papers each question (or its variations) appeared in

## Notes

- This runs on Flask's built-in development server, intended for local testing only. For a real deployment, use a production WSGI server (e.g. Gunicorn) behind HTTPS.
- Uploaded files are deleted from the server immediately after processing — nothing is stored long-term.
