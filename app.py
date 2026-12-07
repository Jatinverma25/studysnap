import os
import json
import re
import secrets
import sqlite3
import datetime
import tempfile
import time
from flask import Flask, render_template, request, jsonify, session, make_response
from html import escape
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from google import genai
from google.genai import types
from gemini_retry import (
    call_gemini_with_retry,
    retry_gemini_operation,
    is_temporary_error,
    FRIENDLY_BUSY_MESSAGE,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 1. Load environment variables from local .env and Vercel project settings
load_dotenv()
for extra_env in ['/etc/secrets/.env', os.path.join(BASE_DIR, '.env')]:
    if os.path.exists(extra_env):
        load_dotenv(extra_env, override=False)

# 2. Configure Flask with explicit absolute paths for templates and static files (critical for Vercel)
app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, 'templates'),
    static_folder=os.path.join(BASE_DIR, 'static'),
    static_url_path='/static'
)
# Limit maximum upload size to 15 MB (large binaries are the main cause of
# out-of-memory restarts on Vercel's 1 GB function memory).
app.config['MAX_CONTENT_LENGTH'] = 15 * 1024 * 1024

# 3b. Login sessions: Flask stores a signed cookie in the browser, so no
# server-side session storage is needed (works on serverless too). A stable
# STUDY_SNAP_SECRET_KEY keeps users logged in across redeploys; a random
# fallback simply signs everyone out on restart.
app.secret_key = os.environ.get('STUDYSNAP_SECRET_KEY') or secrets.token_hex(32)
app.permanent_session_lifetime = datetime.timedelta(days=30)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    # Only transmit the session cookie over HTTPS when deployed on Vercel (https).
    SESSION_COOKIE_SECURE=bool(os.environ.get('VERCEL')),
)

# 3. Determine data directory: on Vercel / Serverless, project files are read-only, so use /tmp
# NOTE on persistence: /tmp is ephemeral (wiped on cold start/redeploy) and each
# serverless instance can see a different copy. SQLite history
# therefore cannot stay consistent across instances. For production persistence,
# mount a persistent disk and set STUDY_SNAP_DATA_DIR to it (or migrate to an
# external DB like Postgres). Single worker is also required for SQLite.
is_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
DATA_DIR = os.environ.get("STUDY_SNAP_DATA_DIR") or (tempfile.gettempdir() if is_serverless else BASE_DIR)

DB_PATH = os.path.join(DATA_DIR, 'quiz_history.db')
JSON_PATH = os.path.join(DATA_DIR, 'quiz_history.json')

SQLITE_TIMEOUT_SECONDS = 30.0


def get_db_connection():
    """Opens a SQLite connection hardened for concurrent web use.

    Enables WAL mode + NORMAL synchronous + a generous busy timeout so that a
    read arriving while a quiz result is being saved waits instead of failing
    with "database is locked" (which previously made My Progress show stats
    but no history, or vice versa).
    """
    conn = sqlite3.connect(DB_PATH, timeout=SQLITE_TIMEOUT_SECONDS, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(f"PRAGMA busy_timeout={int(SQLITE_TIMEOUT_SECONDS * 1000)};")
        conn.execute("PRAGMA synchronous=NORMAL;")
    except Exception:
        pass
    return conn


def _is_locked_error(exc):
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower()


def execute_db_with_retry(operation, attempts=4):
    """Runs a DB operation, retrying with backoff on 'database is locked'."""
    last_error = None
    for i in range(attempts):
        try:
            return operation()
        except Exception as e:
            last_error = e
            if _is_locked_error(e) and i < attempts - 1:
                time.sleep(0.15 * (i + 1))
                continue
            raise
    raise last_error


def atomic_write_json(path, data):
    """Writes JSON atomically (temp file + rename) so concurrent quiz saves
    can never leave a half-written, corrupt history file behind."""
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        raise


def init_db():
    """Initializes the SQLite database for quiz results tracking and accounts."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS quiz_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_name TEXT NOT NULL,
                score INTEGER NOT NULL,
                total INTEGER NOT NULL DEFAULT 10,
                percentage REAL NOT NULL,
                performance_message TEXT,
                difficulty TEXT DEFAULT 'medium',
                created_at TEXT NOT NULL
            )
        ''')
        # Accounts for the login screen. Passwords are only ever stored
        # hashed (werkzeug), never in readable form.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                display_name TEXT,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        ''')
        cursor.execute("PRAGMA table_info(quiz_results)")
        columns = [row[1] for row in cursor.fetchall()]
        if "difficulty" not in columns:
            cursor.execute("ALTER TABLE quiz_results ADD COLUMN difficulty TEXT DEFAULT 'medium'")
        # Existing rows (created before accounts existed) keep user_id NULL,
        # which is exactly the "guest" bucket, so old local data still shows.
        if "user_id" not in columns:
            cursor.execute("ALTER TABLE quiz_results ADD COLUMN user_id INTEGER")
        conn.commit()
        conn.close()
    except Exception as e:
        app.logger.warning(f"Could not initialize SQLite DB at {DB_PATH}: {e}")


# Initialize DB table on startup
init_db()


# --- Auth helpers ---------------------------------------------------------
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(raw):
    """Lowercases and trims an email; returns None when it is not valid."""
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    if len(email) > 254 or not EMAIL_REGEX.match(email):
        return None
    return email


def get_current_user():
    """Returns the logged-in user (dict) or None for guests. Reads the signed
    session cookie set by /login or /signup."""
    user_id = session.get('user_id')
    if not user_id:
        return None

    def _fetch():
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, email, display_name, created_at FROM users WHERE id = ?",
                (user_id,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    try:
        return execute_db_with_retry(_fetch)
    except Exception as e:
        app.logger.warning(f"Could not fetch current user: {e}")
        return None


def find_gemini_api_key():
    """
    Robust API key resolution:
    - Checks exact environment variables (GEMINI_API_KEY, GOOGLE_API_KEY, etc.)
    - Case-insensitive & normalized search across all os.environ keys (solves Linux/Vercel case issues)
    - Strips any accidental surrounding quotes or whitespace
    - Checks local .env file
    """
    # 1. Standard environment variable names
    standard_keys = [
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GEMINI_KEY",
        "GOOGLE_KEY",
        "API_KEY",
    ]
    for key in standard_keys:
        val = os.environ.get(key)
        if val and val.strip():
            return val.strip().strip('"').strip("'").strip()

    # 2. Case-insensitive & normalized search across all os.environ keys
    target_names = {"geminiapikey", "googleapikey", "geminikey", "googlekey", "apikey"}
    for k, v in os.environ.items():
        normalized_k = k.lower().replace("_", "").replace("-", "").strip()
        if normalized_k in target_names and v and v.strip():
            return v.strip().strip('"').strip("'").strip()

    # 3. Check local .env file (Vercel injects env vars directly at runtime)
    for env_file in ["/etc/secrets/.env", os.path.join(BASE_DIR, ".env")]:
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            norm = k.strip().lower().replace("_", "").replace("-", "")
                            if norm in target_names:
                                clean_val = v.strip().strip('"').strip("'").strip()
                                if clean_val:
                                    return clean_val
            except Exception:
                pass

    return None


def get_gemini_client():
    api_key = find_gemini_api_key()
    if not api_key:
        # Detect any similar keys to help diagnose typos on Vercel
        matched_keys = [
            k for k in os.environ.keys()
            if any(term in k.upper() for term in ["API", "KEY", "GEMINI", "GOOGLE"])
        ]
        key_hint = f" Found existing environment variables: {matched_keys}." if matched_keys else ""
        raise ValueError(
            f"GEMINI_API_KEY is not detected in environment variables.{key_hint} "
            "Please ensure the variable name is GEMINI_API_KEY (uppercase). On Vercel, add it in Project Settings → Environment Variables, then redeploy."
        )
    # Timeout lives here: this SDK exposes NO per-request timeout kwarg on
    # generate_content(), so http_options is the only supported knob.
    from gemini_retry import REQUEST_TIMEOUT_MS
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
    )


@app.route('/health', methods=['GET'])
@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint to verify hosting environment and API key availability."""
    api_key = find_gemini_api_key()
    has_key = bool(api_key and len(api_key) > 5)
    platform = "local"
    if os.environ.get("VERCEL"):
        platform = "vercel"

    db_ok = False
    db_error = None
    try:
        conn = get_db_connection()
        conn.execute("SELECT 1")
        conn.close()
        db_ok = True
    except Exception as e:
        db_error = str(e)

    return jsonify({
        "status": "ok",
        "platform": platform,
        "api_key_configured": has_key,
        "database_path": DB_PATH,
        "database_ok": db_ok,
        "database_error": db_error,
        "message": "GEMINI_API_KEY is active and detected!" if has_key else "GEMINI_API_KEY is missing from environment"
    })


@app.route('/', methods=['GET'])
@app.route('/api', methods=['GET'])
@app.route('/api/', methods=['GET'])
@app.route('/api/index', methods=['GET'])
@app.route('/api/index.py', methods=['GET'])
def index():
    # The login screen and the header account chip are rendered server-side so
    # signed-in users never see the login form flash on page load.
    user_info = None
    current_user = get_current_user()
    if current_user:
        name = (current_user.get('display_name') or current_user['email'].split('@')[0]).strip()
        user_info = {
            "email": current_user['email'],
            "name": name,
            "initial": (name[0].upper() if name else "U"),
        }
    return render_template('index.html', current_user=user_info)


@app.route('/static/<path:filename>', methods=['GET'])
def serve_static(filename):
    from flask import send_from_directory
    return send_from_directory(app.static_folder, filename)


@app.route('/sw.js', methods=['GET'])
def serve_service_worker():
    """Serves the old service worker file, whose contents now self-unregister.

    Kept temporarily (a few days) so visitors who already have the old worker
    installed receive the cleanup version and have its caches deleted. Remove
    this route (and static/sw.js) afterwards.
    """
    from flask import send_from_directory
    response = send_from_directory(app.static_folder, 'sw.js', mimetype='text/javascript')
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response


@app.route('/signup', methods=['POST'])
@app.route('/api/signup', methods=['POST'])
def signup():
    """Creates a new account and logs the user in immediately."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400

    email = normalize_email(data.get('email'))
    if not email:
        return jsonify({"success": False, "error": "Please enter a valid email address."}), 400

    password = data.get('password')
    if not isinstance(password, str) or len(password) < 6 or len(password) > 128:
        return jsonify({"success": False, "error": "Password must be at least 6 characters."}), 400

    raw_name = data.get('display_name')
    display_name = (str(raw_name).strip()[:40] if raw_name else None) or None

    try:
        def _insert():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
                if cursor.fetchone() is not None:
                    return None
                cursor.execute(
                    "INSERT INTO users (email, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (email, display_name, generate_password_hash(password),
                     datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                )
                conn.commit()
                return cursor.lastrowid
            finally:
                conn.close()

        new_id = execute_db_with_retry(_insert)
        if new_id is None:
            return jsonify({"success": False, "error": "An account with this email already exists."}), 409

        session['user_id'] = new_id
        session.permanent = True
        return jsonify({"success": True, "user": {
            "id": new_id, "email": email, "display_name": display_name
        }})
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/login', methods=['POST'])
@app.route('/api/login', methods=['POST'])
def login():
    """Logs an existing user in by verifying the hashed password."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400

    email = normalize_email(data.get('email'))
    password = data.get('password')
    if not email or not isinstance(password, str) or not password:
        # One generic message for both "unknown email" and "wrong password" so
        # nobody can probe which emails are registered.
        return jsonify({"success": False, "error": "Incorrect email or password."}), 401

    try:
        def _fetch():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, email, display_name, password_hash FROM users WHERE email = ?",
                    (email,)
                )
                row = cursor.fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

        user = execute_db_with_retry(_fetch)
        if not user or not check_password_hash(user['password_hash'], password):
            return jsonify({"success": False, "error": "Incorrect email or password."}), 401

        session['user_id'] = user['id']
        session.permanent = True
        return jsonify({"success": True, "user": {
            "id": user['id'], "email": user['email'], "display_name": user.get('display_name')
        }})
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/logout', methods=['POST'])
@app.route('/api/logout', methods=['POST'])
def logout():
    """Clears the session cookie."""
    session.clear()
    return jsonify({"success": True})


@app.route('/me', methods=['GET'])
@app.route('/api/me', methods=['GET'])
def me():
    """Tells the page who is signed in (drives the login screen + header chip)."""
    user = get_current_user()
    if not user:
        return jsonify({"success": True, "authenticated": False})
    return jsonify({"success": True, "authenticated": True, "user": {
        "id": user['id'], "email": user['email'], "display_name": user.get('display_name')
    }})


# Accounts allowed to view the admin dashboard.
ADMIN_EMAILS = ['alexx11706@gmail.com', 'flicker@example.com']


@app.route('/admin/users', methods=['GET'])
def admin_users():
    """Admin-only user list. Signed-in accounts in ADMIN_EMAILS see every
    user; anyone else (including guests) gets 403."""
    user = get_current_user()
    if not user or user.get('email') not in ADMIN_EMAILS:
        return make_response("403 Forbidden: you do not have access to this page.", 403)

    def _fetch():
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, email, display_name, created_at FROM users ORDER BY id ASC"
            )
            return [dict(row) for row in cursor.fetchall()]
        finally:
            conn.close()

    try:
        users = execute_db_with_retry(_fetch)
    except Exception as e:
        return make_response(f"Database error: {str(e)}", 500)

    rows_html = "".join(
        "<tr>"
        f"<td>{u['id']}</td>"
        f"<td>{escape(u['email'] or '')}</td>"
        f"<td>{escape(u.get('display_name') or '')}</td>"
        f"<td>{escape(u.get('created_at') or '')}</td>"
        "</tr>"
        for u in users
    )
    return make_response(f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>StudySnap Admin — Users</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; background: #0c0817; color: #ede7fa; padding: 32px; }}
  table {{ border-collapse: collapse; width: 100%; max-width: 720px; background: rgba(255,255,255,0.04); }}
  th, td {{ border: 1px solid rgba(168,85,247,0.25); padding: 10px 14px; text-align: left; }}
  th {{ background: rgba(124,58,237,0.25); color: #c4b5fd; }}
  h1 {{ font-size: 1.4rem; }} p {{ color: #a78bfa; }}
</style></head>
<body>
<h1>StudySnap — Registered Users ({len(users)} total)</h1>
<table>
  <thead><tr><th>ID</th><th>Email</th><th>Display Name</th><th>Created At</th></tr></thead>
  <tbody>{rows_html}</tbody>
</table>
<p><a href="/" style="color:#8b5cf6">Back to StudySnap</a></p>
</body>
</html>""", 200)


def parse_gemini_json(raw_text):
    """Parses JSON returned by Gemini, tolerating markdown fences and the
    stray LaTeX backslashes Gemini often emits inside JSON strings
    (e.g. "\\sqrt" -> "\\sqrt" which is an invalid JSON escape)."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Escape backslashes that are not part of a valid JSON escape
        # sequence (LaTeX commands like \\alpha, \\sqrt survive intact).
        repaired = re.sub(r'\\(?!["\\/bfnrtuUx])', r'\\\\', cleaned)
        return json.loads(repaired)


@app.route('/summarize', methods=['POST'])
@app.route('/api/summarize', methods=['POST'])
def summarize():
    # 1. Validate file presence
    if 'pdf' not in request.files:
        return jsonify({"success": False, "error": "No PDF file uploaded."}), 400

    file = request.files['pdf']
    if not file or file.filename == '':
        return jsonify({"success": False, "error": "No file selected."}), 400

    if not file.filename.lower().endswith('.pdf'):
        return jsonify({"success": False, "error": "Only PDF files are supported."}), 400

    temp_path = None
    uploaded_file = None
    client = None

    try:
        # 2. Initialize Gemini Client
        client = get_gemini_client()

        # 3. Save uploaded file to a temporary location
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            file.save(tmp.name)
            temp_path = tmp.name

        # 4. Upload file to Google Gemini Files API with automatic retry logic
        uploaded_file = retry_gemini_operation(
            lambda: client.files.upload(file=temp_path),
            max_attempts=4,
            retry_delay_seconds=3.0,
            operation_name="Files.upload"
        )

        # 5. Formulate prompt requesting all three summary modes in structured JSON
        prompt = r"""
        You are an expert educational companion and study assistant. Analyze this uploaded PDF document in depth.
        Generate three distinct summaries formatted in Markdown, tailored to different learning styles:

        1. EASY MODE (Beginner-Friendly):
           - Break down the core concepts using simple, plain everyday English.
           - Avoid technical jargon, or explain it immediately with accessible analogies.
           - Provide high-level takeaways, core ideas, and a bulleted review.
           - Write math using LaTeX notation (e.g., $I_a = \sqrt{2} I \cos(\omega t)$) so it can be rendered properly. Keep LaTeX simple and standard.

        2. DEEP MODE (Technical & Comprehensive):
           - Provide an exhaustive, detailed study breakdown of the paper/document.
           - Retain technical and domain-specific terminology with clear explanations.
           - Cover methodology, architecture, mathematical formulation (if present), nuances, and conclusions.
           - Write math using LaTeX notation (e.g., $I_a = \sqrt{2} I \cos(\omega t)$) so it can be rendered properly. Keep LaTeX simple and standard.

        3. FUN MODE (Analogies & Emojis):
           - Explain the material using creative, funny, and relatable real-world analogies.
           - Use a conversational, engaging, and lively tone.
           - Sprinkle relevant emojis throughout to make it entertaining and memorable.
           - Write math using LaTeX notation (e.g., $I_a = \sqrt{2} I \cos(\omega t)$) so it can be rendered properly. Keep LaTeX simple and standard.

        Return your output strictly as a JSON object with this exact structure:
        {
          "easy": "Markdown text for Easy Mode...",
          "deep": "Markdown text for Deep Mode...",
          "fun": "Markdown text for Fun Mode..."
        }
        """

        # 6. Generate content with automatic retry (4 attempts, 3s delay) and updated fallback chain
        result = call_gemini_with_retry(
            client=client,
            contents=[uploaded_file, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            ),
            primary_model="gemini-3.1-flash-lite",
            fallback_models=[
                "gemini-3.5-flash-lite",
                "gemini-flash-latest",
            ],
            max_attempts=4,
            retry_delay_seconds=3.0,
            api_method="generate_content",
        )

        if not result["success"]:
            # If all attempts and fallback fail, return friendly error message
            return jsonify({
                "success": False,
                "error": FRIENDLY_BUSY_MESSAGE
            }), 503

        # 7. Parse JSON output (tolerates markdown fences + stray LaTeX escapes)
        try:
            summaries = parse_gemini_json(result["text"])
        except json.JSONDecodeError as e:
            print(f"[summarize] Gemini returned unparseable JSON: {e}")
            return jsonify({
                "success": False,
                "error": "The AI returned a malformed response. Please try again."
            }), 502

        return jsonify({
            "success": True,
            "filename": file.filename,
            "model_used": result.get("model_used"),
            "attempts": result.get("attempts"),
            "summaries": {
                "easy": summaries.get("easy", "No easy summary generated."),
                "deep": summaries.get("deep", "No deep summary generated."),
                "fun": summaries.get("fun", "No fun summary generated.")
            }
        })

    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as e:
        if is_temporary_error(e):
            return jsonify({"success": False, "error": FRIENDLY_BUSY_MESSAGE}), 503
        return jsonify({"success": False, "error": f"Gemini Error: {str(e)}"}), 500
    finally:
        # Cleanup local temporary file
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        # Cleanup uploaded file from Gemini server
        if client and uploaded_file and hasattr(uploaded_file, 'name'):
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


@app.route('/word-help', methods=['POST'])
@app.route('/api/word-help', methods=['POST'])
def word_help():
    """Explains a term ONLY in the context of the uploaded PDF using Gemini with retry logic."""
    term = request.form.get('term', '').strip()
    if not term:
        return jsonify({"success": False, "error": "Please enter a term to explain."}), 400

    # 1. Validate file presence
    file = request.files.get('pdf') or request.files.get('file')
    if not file or file.filename == '':
        return jsonify({"success": False, "error": "Please upload a PDF first"}), 400

    if not file.filename.lower().endswith('.pdf'):
        return jsonify({"success": False, "error": "Only PDF files are supported."}), 400

    temp_path = None
    uploaded_file = None
    client = None

    try:
        # 2. Initialize Gemini Client
        client = get_gemini_client()

        # 3. Save uploaded file to a temporary location
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            file.save(tmp.name)
            temp_path = tmp.name

        # 4. Upload file to Google Gemini Files API with automatic retry logic
        uploaded_file = retry_gemini_operation(
            lambda: client.files.upload(file=temp_path),
            max_attempts=4,
            retry_delay_seconds=3.0,
            operation_name="Files.upload (Word Help)"
        )

        # 5. Formulate prompt requesting concise explanation in context of PDF
        instruction = (
            "Explain this term ONLY in the context of the uploaded PDF. "
            "Give: (1) simple meaning in 1-2 lines, (2) why it matters in this chapter, (3) one example. "
            'If the term is not related to the PDF, say exactly: "This term doesn\'t appear in your document." '
            "Keep any math in LaTeX notation. No extra unrelated information."
        )
        prompt = f'Term: "{term}"\n\n{instruction}'

        # 6. Generate content with automatic retry (4 attempts, 3s delay) and fallback chain
        result = call_gemini_with_retry(
            client=client,
            contents=[uploaded_file, prompt],
            primary_model="gemini-3.1-flash-lite",
            fallback_models=[
                "gemini-3.5-flash-lite",
                "gemini-flash-latest",
            ],
            max_attempts=4,
            retry_delay_seconds=3.0,
            api_method="generate_content",
        )

        if not result["success"]:
            return jsonify({
                "success": False,
                "error": FRIENDLY_BUSY_MESSAGE
            }), 503

        explanation = result["text"].strip()
        is_not_found = "This term doesn't appear in your document." in explanation

        return jsonify({
            "success": True,
            "term": term,
            "explanation": explanation,
            "not_found": is_not_found,
            "filename": file.filename,
            "model_used": result.get("model_used"),
            "attempts": result.get("attempts")
        })

    except Exception as e:
        app.logger.error(f"Error in word_help: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500

    finally:
        # Clean up temporary local file
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        # Clean up Gemini uploaded file
        if client and uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


@app.route('/quiz/generate', methods=['POST'])
@app.route('/api/quiz/generate', methods=['POST'])
def generate_quiz():
    """Generates customized multiple-choice questions (10, 20, 30, 40, 50) and difficulty (easy, medium, hard) from the uploaded PDF content only."""
    # 1. Validate file presence
    if 'pdf' not in request.files:
        return jsonify({"success": False, "error": "No PDF file uploaded for quiz."}), 400

    file = request.files['pdf']
    if not file or file.filename == '':
        return jsonify({"success": False, "error": "No file selected."}), 400

    if not file.filename.lower().endswith('.pdf'):
        return jsonify({"success": False, "error": "Only PDF files are supported."}), 400

    # 1b. Parse user decision parameters: number of questions & difficulty
    num_questions = request.form.get('num_questions', default=10, type=int)
    if num_questions not in [10, 20, 30, 40, 50]:
        num_questions = 10

    difficulty = str(request.form.get('difficulty', 'medium')).lower().strip()
    if difficulty not in ['easy', 'medium', 'hard']:
        difficulty = 'medium'

    temp_path = None
    uploaded_file = None
    client = None

    try:
        # 2. Initialize Gemini Client
        client = get_gemini_client()

        # 3. Save uploaded file to a temporary location
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            file.save(tmp.name)
            temp_path = tmp.name

        # 4. Upload file to Google Gemini Files API with automatic retry logic
        uploaded_file = retry_gemini_operation(
            lambda: client.files.upload(file=temp_path),
            max_attempts=4,
            retry_delay_seconds=3.0,
            operation_name="Files.upload (Quiz)"
        )

        # 5. Formulate prompt requesting customized MCQs from the PDF content only
        difficulty_instructions = {
            'easy': (
                "DIFFICULTY LEVEL: EASY\n"
                "- Focus on straightforward definitions, explicit factual statements, key vocabulary, and foundational concepts.\n"
                "- Distractors should be clear and distinct, without tricky double negatives or subtle ambiguity."
            ),
            'medium': (
                "DIFFICULTY LEVEL: MEDIUM\n"
                "- Focus on conceptual understanding, cause-and-effect relationships, and practical comprehension of the document.\n"
                "- Distractors should be plausible and test authentic comprehension rather than simple keyword matching."
            ),
            'hard': (
                "DIFFICULTY LEVEL: HARD\n"
                "- Focus on advanced analytical questions, methodology details, technical nuances, edge cases, and cross-section synthesis.\n"
                "- Distractors should be sophisticated, challenging misconceptions and testing thorough document mastery."
            )
        }

        diff_guide = difficulty_instructions.get(difficulty, difficulty_instructions['medium'])

        quiz_prompt = f"""
        You are an expert academic examiner and educator. Analyze the attached PDF document thoroughly.
        Generate exactly {num_questions} multiple-choice questions (MCQs) that evaluate comprehension of key concepts, factual findings, methods, and insights strictly found in this document.

        {diff_guide}

        STRICT REQUIREMENTS:
        1. Rely ONLY on the information presented in the provided PDF. Do not invent or assume external facts.
        2. Create exactly {num_questions} questions numbered 1 to {num_questions}.
        3. Each question must have exactly 4 plausible, distinct options.
        4. "correct_answer" MUST match one of the 4 options verbatim.
        5. "explanation" must clearly explain why the correct answer is right based directly on the document text.
        6. Mathematical notation: Write any mathematical formulas, expressions, variables, or equations strictly using standard LaTeX notation enclosed in dollar signs (e.g., $E = mc^2$, $\\sqrt{{x^2 + y^2}}$, $\\frac{{a}}{{b}}$, $\\theta$, $\\omega$) so they can be rendered properly with KaTeX. Keep LaTeX simple and standard.

        Return your output STRICTLY as a JSON array of {num_questions} question objects with this exact structure:
        [
          {{
            "id": 1,
            "question": "Question text here?",
            "options": ["Option A text", "Option B text", "Option C text", "Option D text"],
            "correct_answer": "Option B text",
            "explanation": "According to the document, ..."
          }}
        ]
        """

        # 6. Generate content with automatic retry (4 attempts, 3s delay) and updated fallback chain
        result = call_gemini_with_retry(
            client=client,
            contents=[uploaded_file, quiz_prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            ),
            primary_model="gemini-3.1-flash-lite",
            fallback_models=[
                "gemini-3.5-flash-lite",
                "gemini-flash-latest",
            ],
            max_attempts=4,
            retry_delay_seconds=3.0,
            api_method="generate_content",
        )

        if not result["success"]:
            return jsonify({
                "success": False,
                "error": FRIENDLY_BUSY_MESSAGE
            }), 503

        # 7. Parse JSON output (tolerates markdown fences + stray LaTeX escapes)
        try:
            questions = parse_gemini_json(result["text"])
        except json.JSONDecodeError as e:
            print(f"[quiz/generate] Gemini returned unparseable JSON: {e}")
            return jsonify({
                "success": False,
                "error": "The AI returned a malformed response. Please try again."
            }), 502

        # If model returned an object with a "questions" key instead of direct array:
        if isinstance(questions, dict):
            for key in ["questions", "quiz", "items"]:
                if key in questions and isinstance(questions[key], list):
                    questions = questions[key]
                    break

        if not isinstance(questions, list):
            raise ValueError(f"Expected a list of {num_questions} questions from Gemini model.")

        return jsonify({
            "success": True,
            "filename": file.filename,
            "num_questions": len(questions),
            "requested_questions": num_questions,
            "difficulty": difficulty,
            "model_used": result.get("model_used"),
            "attempts": result.get("attempts"),
            "questions": questions
        })

    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400
    except Exception as e:
        if is_temporary_error(e):
            return jsonify({"success": False, "error": FRIENDLY_BUSY_MESSAGE}), 503
        return jsonify({"success": False, "error": f"Gemini Error: {str(e)}"}), 500
    finally:
        # Cleanup local temporary file
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        # Cleanup uploaded file from Gemini server
        if client and uploaded_file and hasattr(uploaded_file, 'name'):
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


@app.route('/quiz/save', methods=['POST'])
@app.route('/api/quiz/save', methods=['POST'])
def save_quiz_result():
    """Saves a quiz score and metadata to SQLite database and JSON file."""
    try:
        # silent=True: a missing/wrong Content-Type must not raise a raw 415 HTML
        # error page; we return a clean JSON 400 instead.
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400

        # pdf_name is rendered into other users' dashboards: sanitize it (defense
        # in depth alongside client-side escaping). '<' and '>' never appear in
        # legitimate filenames and are illegal on Windows.
        raw_pdf_name = data.get("pdf_name", "document.pdf")
        pdf_name = str(raw_pdf_name) if raw_pdf_name is not None else "document.pdf"
        pdf_name = pdf_name.replace("\x00", "").replace("<", "").replace(">", "").strip()[:255] or "document.pdf"

        try:
            score = int(data.get("score", 0))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "'score' must be an integer."}), 400
        try:
            total = int(data.get("total", 10))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "'total' must be an integer."}), 400
        if score < 0 or total < 1:
            return jsonify({"success": False, "error": "'score' must be >= 0 and 'total' must be >= 1."}), 400

        # Percentage is always recomputed server-side so a client can never store
        # a percentage inconsistent with the score it submitted.
        percentage = round((score / total) * 100, 1) if total > 0 else 0.0

        performance_message = str(data.get("performance_message") or "")[:500]
        difficulty = str(data.get("difficulty", "medium")).lower().strip()

        # created_at is only trusted if it parses as a real timestamp in the
        # expected format; otherwise stamp it server-side.
        created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        raw_created_at = data.get("created_at")
        if raw_created_at and isinstance(raw_created_at, str):
            try:
                datetime.datetime.strptime(raw_created_at[:19], "%Y-%m-%d %H:%M:%S")
                created_at = raw_created_at[:19]
            except (ValueError, TypeError):
                pass

        # 1. Save to SQLite database (retries on 'database is locked')
        current_user = get_current_user()
        user_id = current_user['id'] if current_user else None

        def _insert():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO quiz_results (pdf_name, score, total, percentage, performance_message, difficulty, created_at, user_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pdf_name, score, total, percentage, performance_message, difficulty, created_at, user_id)
                )
                record_id = cursor.lastrowid
                conn.commit()
                return record_id
            finally:
                conn.close()

        record_id = execute_db_with_retry(_insert)

        # 2. Also append to JSON file for easy data export / inspection
        history_entry = {
            "id": record_id,
            "pdf_name": pdf_name,
            "score": score,
            "total": total,
            "percentage": percentage,
            "performance_message": performance_message,
            "difficulty": difficulty,
            "created_at": created_at,
            "user_id": user_id
        }
        history = []
        if os.path.exists(JSON_PATH):
            try:
                with open(JSON_PATH, "r", encoding="utf-8") as f:
                    history = json.load(f)
            except Exception:
                history = []
        history.append(history_entry)
        atomic_write_json(JSON_PATH, history)

        return jsonify({"success": True, "id": record_id, "saved_at": created_at})
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/quiz/history', methods=['GET'])
@app.route('/api/quiz/history', methods=['GET'])
def get_quiz_history():
    """Retrieves past quiz attempts from SQLite, scoped to the signed-in user.

    Quiz history is login-only: guests (no session) get 401 so the shared
    anonymous bucket can no longer leak one guest's scores to another.
    """
    try:
        current_user = get_current_user()

        if not current_user:
            return jsonify({
                "success": False,
                "error": "Please log in to save and track your progress."
            }), 401

        def _fetch():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM quiz_results WHERE user_id = ? ORDER BY id DESC",
                    (current_user['id'],)
                )
                return [dict(row) for row in cursor.fetchall()]
            finally:
                conn.close()

        rows = execute_db_with_retry(_fetch)
        return jsonify({"success": True, "history": rows})
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/quiz/reset', methods=['POST'])
@app.route('/api/quiz/reset', methods=['POST'])
def reset_quiz_data():
    """Resets the current user's quiz history so they can start fresh.

    Guests reset the anonymous (user_id IS NULL) bucket; logging in never
    deletes another user's data.
    """
    try:
        current_user = get_current_user()

        # 1. Clear SQLite table (scoped to the current user / guest bucket)
        def _clear():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                if current_user:
                    cursor.execute(
                        "DELETE FROM quiz_results WHERE user_id = ?",
                        (current_user['id'],)
                    )
                    # Only the anonymous bucket may reset the shared id counter.
                else:
                    cursor.execute("DELETE FROM quiz_results WHERE user_id IS NULL")
                    try:
                        cursor.execute("DELETE FROM sqlite_sequence WHERE name='quiz_results'")
                    except Exception:
                        pass
                conn.commit()
            finally:
                conn.close()

        execute_db_with_retry(_clear)

        # 2. Reset JSON backup file to an empty list
        atomic_write_json(JSON_PATH, [])

        return jsonify({
            "success": True,
            "message": "All progress data and quiz history have been reset successfully."
        })
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.route('/quiz/stats', methods=['GET'])
@app.route('/api/quiz/stats', methods=['GET'])
@app.route('/quiz/progress', methods=['GET'])
@app.route('/api/quiz/progress', methods=['GET'])
def get_quiz_stats():
    """Computes aggregated quiz stats + full history, scoped to the signed-in
    user. Login-only: guests (no session) get 401 so the shared anonymous
    bucket cannot leak one guest's scores to another."""
    try:
        current_user = get_current_user()

        if not current_user:
            return jsonify({
                "success": False,
                "error": "Please log in to save and track your progress."
            }), 401

        def _fetch():
            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM quiz_results WHERE user_id = ? ORDER BY id DESC",
                    (current_user['id'],)
                )
                return [dict(row) for row in cursor.fetchall()]
            finally:
                conn.close()

        rows = execute_db_with_retry(_fetch)

        total_quizzes = len(rows)
        if total_quizzes == 0:
            return jsonify({
                "success": True,
                "history": [],
                "stats": {
                    "total_quizzes": 0,
                    "average_score": 0.0,
                    "best_score": "0%",
                    "best_score_val": 0,
                    "best_score_total": 0,
                    "best_score_pct": 0.0,
                    "total_questions": 0,
                    "total_correct": 0,
                    "overall_accuracy": 0.0,
                    "level": "Beginner",
                    "level_title": "Beginner",
                    "level_emoji": "sprout",
                    "tier_label": "Tier 1: Novice Explorer",
                    "level_desc": "Starting your knowledge journey and building foundation",
                    "next_level": "Learner",
                    "progress_to_next": 0.0,
                    "points_needed": 40.0
                }
            })

        total_questions = sum(int(r.get('total') or 10) for r in rows)
        total_correct = sum(int(r.get('score') or 0) for r in rows)
        overall_accuracy = round((total_correct / total_questions) * 100, 1) if total_questions > 0 else 0.0

        avg_pct = round(sum(float(r.get('percentage') or 0.0) for r in rows) / total_quizzes, 1)

        best_row = max(rows, key=lambda r: float(r.get('percentage') or 0.0))
        best_pct = round(float(best_row.get('percentage') or 0.0), 1)
        best_score_str = f"{best_pct}% ({best_row.get('score')}/{best_row.get('total')})"

        # Level determination based on average score:
        # Beginner (<40%), Learner (40-60%), Scholar (60-80%), Master (80%+)
        if avg_pct < 40.0:
            level = "Beginner"
            level_emoji = "sprout"
            tier_label = "Tier 1: Novice Explorer"
            level_desc = "Starting your knowledge journey and building foundation"
            next_level = "Learner"
            progress_to_next = round(min(100.0, max(0.0, (avg_pct / 40.0) * 100)), 1)
            points_needed = round(max(0.0, 40.0 - avg_pct), 1)
        elif avg_pct < 60.0:
            level = "Learner"
            level_emoji = "zap"
            tier_label = "Tier 2: Knowledge Builder"
            level_desc = "Building core foundations and solid understanding"
            next_level = "Scholar"
            progress_to_next = round(min(100.0, max(0.0, ((avg_pct - 40.0) / 20.0) * 100)), 1)
            points_needed = round(max(0.0, 60.0 - avg_pct), 1)
        elif avg_pct < 80.0:
            level = "Scholar"
            level_emoji = "gem"
            tier_label = "Tier 3: Academic Adept"
            level_desc = "Mastering complex concepts and deep technical comprehension"
            next_level = "Master"
            progress_to_next = round(min(100.0, max(0.0, ((avg_pct - 60.0) / 20.0) * 100)), 1)
            points_needed = round(max(0.0, 80.0 - avg_pct), 1)
        elif avg_pct < 100.0:
            level = "Master"
            level_emoji = "crown"
            tier_label = "Tier 4: Apex Grandmaster"
            level_desc = "Exceptional retention and complete document mastery"
            next_level = "Impossible"
            progress_to_next = round(min(100.0, max(0.0, ((avg_pct - 80.0) / 20.0) * 100)), 1)
            points_needed = round(max(0.0, 100.0 - avg_pct), 1)
        else:
            level = "Impossible"
            level_emoji = "infinity"
            tier_label = "Tier 5: Transcendent Godlike"
            level_desc = "Transcendental Perfection! Flawless 100% accuracy — truly impossible mastery achieved!"
            next_level = "Max Level"
            progress_to_next = 100.0
            points_needed = 0.0

        return jsonify({
            "success": True,
            "history": rows,
            "stats": {
                "total_quizzes": total_quizzes,
                "average_score": avg_pct,
                "best_score": best_score_str,
                "best_score_val": best_row.get('score'),
                "best_score_total": best_row.get('total'),
                "best_score_pct": best_pct,
                "total_questions": total_questions,
                "total_correct": total_correct,
                "overall_accuracy": overall_accuracy,
                "level": level,
                "level_title": level,
                "level_emoji": level_emoji,
                "tier_label": tier_label,
                "level_desc": level_desc,
                "next_level": next_level,
                "progress_to_next": progress_to_next,
                "points_needed": points_needed
            }
        })
    except Exception as e:
        if _is_locked_error(e):
            return jsonify({"success": False, "error": "Database is busy, please try again."}), 503
        return jsonify({"success": False, "error": str(e)}), 500


@app.errorhandler(404)
def handle_404(e):
    return jsonify({
        "error": "The requested API endpoint was not found (404).",
        "success": False
    }), 404


@app.errorhandler(405)
def handle_405(e):
    return jsonify({
        "error": "Method Not Allowed (405). Please check your HTTP request method.",
        "success": False
    }), 405


@app.errorhandler(413)
def handle_413(e):
    return jsonify({
        "error": "That PDF is too large — the limit is 15 MB. Please upload a smaller file.",
        "success": False
    }), 413


@app.errorhandler(500)
def handle_500(e):
    return jsonify({
        "error": "Internal server error occurred on the server (500).",
        "success": False
    }), 500


@app.errorhandler(Exception)
def handle_exception(e):
    # Log full traceback on the server
    app.logger.error(f"Unhandled Server Error: {str(e)}", exc_info=True)
    return jsonify({
        "error": f"Server encountered an error: {str(e)}",
        "success": False
    }), 500


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    print(f"[*] StudySnap is running on http://127.0.0.1:{port}")
    app.run(host='0.0.0.0', port=port, debug=debug)
