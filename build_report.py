"""Builds the StudySnap mini-project report as a Word document."""
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

doc = Document()

# ---- base styles ----
normal = doc.styles["Normal"]
normal.font.name = "Calibri"
normal.font.size = Pt(11)

def heading(text, level=1):
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x4C, 0x1D, 0x95)
    return h

def para(text, bold=False, italic=False, size=None):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.bold = bold
    r.italic = italic
    if size:
        r.font.size = Pt(size)
    return p

def bullets(items):
    for it in items:
        doc.add_paragraph(it, style="List Bullet")

def table(rows, header=True):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = t.cell(i, j)
            cell.text = str(val)
            if header and i == 0:
                for r in cell.paragraphs[0].runs:
                    r.bold = True
    return t

# ================= TITLE PAGE =================
for _ in range(4):
    doc.add_paragraph()
para("STUDYSNAP", bold=True, size=40).alignment = WD_ALIGN_PARAGRAPH.CENTER
p = para("AI-Powered PDF Study Companion", size=18)
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p = para("A Mini Project Report", size=14)
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
doc.add_paragraph()
para("Submitted in partial fulfillment of the requirements for the degree/diploma",
     italic=True, size=11).alignment = WD_ALIGN_PARAGRAPH.CENTER
doc.add_paragraph()
info = table([
    ["Submitted By", "Jatin Verma"],
    ["Roll Number", "________________"],
    ["Program", "________________"],
    ["College / Institute", "________________"],
    ["Academic Year", "2025–2026"],
    ["Project Guide", "________________"],
], header=False)
info.alignment = WD_ALIGN_PARAGRAPH.CENTER
p = para("(Replace the blank fields above with your details before printing.)", italic=True, size=9)
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
doc.add_page_break()

# ================= 1. INTRODUCTION =================
heading("1. Introduction", 1)
para(
    "StudySnap is an AI-powered web application that converts any PDF document into "
    "interactive study material. A student uploads a PDF; the application uses Google's "
    "Gemini artificial intelligence to read the document and generate summaries in three "
    "different styles, build a timed multiple-choice quiz, produce flashcards, and prepare "
    "a one-page exam cram sheet. Every quiz attempt is recorded, so the student can track "
    "scores, accuracy, and a daily study streak over time."
)
para(
    "The project is built as a single-page web application with a Python (Flask) backend, "
    "a plain HTML/CSS/JavaScript frontend, a SQLite database for storing user accounts and "
    "quiz history, and the Google Gemini API as the AI engine. It can be installed on a "
    "phone or laptop like a native application (Progressive Web App) and works on any "
    "modern browser."
)

heading("1.1 Purpose", 2)
para(
    "Reading long PDF notes is passive and slow: students lose focus and cannot easily "
    "measure how much they actually remember. StudySnap turns the same document into an "
    "active study session — read a simplified or detailed summary, get quizzed on it, and "
    "watch progress accumulate — so revision becomes faster and measurable."
)

# ================= 2. PROBLEM STATEMENT =================
heading("2. Problem Statement", 1)
bullets([
    "Students receive study material as long PDFs that are time-consuming to revise.",
    "Reading alone is passive: it does not guarantee retention or understanding.",
    "Students have no easy way to self-test on exactly the content of their own notes.",
    "Progress (scores, accuracy, study consistency) is usually not tracked at all.",
    "Commercial tools are generic, paid, and not built around a student's own documents.",
])

heading("2.1 Proposed Solution", 2)
para(
    "A single web application where a student uploads a PDF and receives AI-generated "
    "summaries in three difficulty styles, an automatically generated quiz with a 30-second "
    "timer per question, flashcards and a cheat sheet extracted from the same content, plus a "
    "personal dashboard that saves every attempt, computes statistics, and maintains a daily "
    "study streak. Progress is private to each user account; guests can try the app without "
    "signing up."
)

# ================= 3. OBJECTIVES =================
heading("3. Objectives", 1)
bullets([
    "Accept any PDF (up to 30 MB) and process it with the Gemini AI.",
    "Generate three summary modes — Easy (beginner-friendly), Deep (technical), and Fun (analogies).",
    "Generate a customizable multiple-choice quiz (number of questions, difficulty) from the same PDF.",
    "Build flashcards and a printable exam cram sheet automatically from the summaries.",
    "Provide a 'Word Help' tool that explains any term in the document's context.",
    "Store quiz results per user and show statistics, a score-trend chart, and a history table.",
    "Encourage daily study habits with a streak calendar.",
    "Support user accounts with secure password storage and private data.",
    "Work as an installable, offline-capable mobile/desktop app (PWA).",
])

# ================= 4. SCOPE =================
heading("4. Scope of the Project", 1)
para(
    "StudySnap is aimed at students and self-learners who already have study material in "
    "PDF form — lecture notes, research papers, textbooks, or handouts. It is a study aid, "
    "not an authoring or grading tool: it does not replace teachers, and quiz results are "
    "for self-assessment rather than formal evaluation. The application is designed for a "
    "single deployment instance (one database) and is ideal for a class, college, or "
    "individual use."
)

# ================= 5. TECHNOLOGY STACK =================
heading("5. Technology Stack", 1)
table([
    ["Layer", "Technology", "Why it was chosen"],
    ["Frontend (UI)", "HTML5, CSS3, plain JavaScript", "Lightweight, fast, no heavy framework; single-page app pattern with sections shown/hidden by JavaScript"],
    ["Backend (Server)", "Python 3 + Flask", "Minimal web framework; easy routing, JSON APIs, and templating"],
    ["AI Engine", "Google Gemini API (google-genai SDK)", "Reads the uploaded PDF and produces summaries, quizzes, and explanations"],
    ["Database", "SQLite", "Serverless single-file database; perfect for accounts and quiz history without setup"],
    ["Password Security", "Werkzeug (PBKDF2 hashing)", "Industry-standard one-way password hashing shipped with Flask"],
    ["Charts", "Chart.js 4.4.4 (CDN)", "Score-trend graphs on the dashboard"],
    ["Math Rendering", "KaTeX 0.16.11 (CDN)", "Renders LaTeX formulas found in summaries"],
    ["Markdown", "marked.js 12.0.2 (CDN)", "Renders AI output as formatted rich text"],
    ["Sanitization", "DOMPurify 3.1.6 (CDN)", "Cleans all AI-generated HTML before it reaches the page"],
    ["Icons", "Lucide outline SVGs (custom helper)", "Consistent monochrome icons that adapt to light/dark themes"],
    ["Web Server", "Vercel Serverless Functions", "Runs the Flask app through api/index.py at the edge"],
    ["Hosting", "Vercel", "Free-tier cloud deployment directly from GitHub"],
    ["Version Control", "Git + GitHub", "Source code, history, and deployment source"],
])

# ================= 6. SYSTEM ARCHITECTURE =================
heading("6. System Architecture", 1)
para(
    "StudySnap uses a classic client–server architecture:"
)
bullets([
    "Client (Browser): renders the single-page UI, captures user actions, and talks to the server through JSON HTTP requests. It never talks to the Gemini API directly.",
    "Server (Flask on Python): serves the page and static files, validates all input, talks to the Gemini AI on the browser's behalf, and reads/writes the SQLite database.",
    "AI Engine (Google Gemini): receives the uploaded PDF and a prompt; returns structured JSON that the server parses and passes back to the browser.",
    "Database (SQLite): stores user accounts and every quiz attempt.",
])
para("Typical request lifecycle (generating a summary):", bold=True)
bullets([
    "1. The student drops a PDF and clicks 'Generate Summaries'.",
    "2. The browser POSTs the file to /summarize (multipart form upload).",
    "3. The server validates the file (PDF only, ≤ 30 MB) and uploads it to Gemini's Files API.",
    "4. The server sends a prompt requesting three Markdown summaries as one strict JSON object.",
    "5. Gemini returns JSON; the server parses and validates it, then replies to the browser.",
    "6. The browser renders the selected mode's Markdown through marked.js + KaTeX, sanitized by DOMPurify.",
])

# ================= 7. HOW IT WORKS =================
heading("7. How the Application Works (User Journey)", 1)
para("Step 1 — Sign in or continue as guest", bold=True)
para(
    "Opening the app shows a minimal login screen. A new visitor creates an account with an "
    "email, name, and password, or clicks 'Continue as Guest' to explore without signing up. "
    "Passwords are hashed before storage and are never readable — not even by the server owner."
)
para("Step 2 — Upload a PDF", bold=True)
para(
    "The home screen shows a drag-and-drop zone. The file is checked for type and size "
    "(PDF only, up to 30 MB) entirely in the browser before anything is sent."
)
para("Step 3 — Choose a summary mode", bold=True)
para(
    "Once processed, three tabs appear: Easy Mode (simple words and analogies), Deep Mode "
    "(detailed and technical), and Fun Mode (lively analogies). All three are generated in a "
    "single AI request; switching tabs is instant."
)
para("Step 4 — Study tools", bold=True)
bullets([
    "Word Help: click the word-help button and type any term — the AI explains it in the context of the uploaded document.",
    "Quiz Mode: choose the number of questions (5–20) and difficulty; the AI writes a multiple-choice quiz from the PDF.",
    "Flashcards: automatically extracted 'term → definition' cards in a 3D flip interface, plus keyboard shortcuts.",
    "Cheat Sheet: a one-page cram sheet with takeaways, formulas, key terms, and common exam traps.",
])
para("Step 5 — Take a quiz", bold=True)
para(
    "Each question has four options and a 30-second timer. The selected option locks "
    "immediately, shows correct/wrong feedback with an explanation, then moves on. Opening "
    "the progress page mid-quiz pauses the timer and resumes it on return. The final screen "
    "shows the score, accuracy, difficulty, and a performance message."
)
para("Step 6 — Track progress", bold=True)
para(
    "Every attempt is saved to the database. 'My Progress' shows totals (quizzes, questions, "
    "average score, best score, accuracy), a score-trend chart, the full attempt history "
    "table, the current rank level, and the daily study streak calendar."
)

# ================= 8. FEATURES =================
heading("8. Features in Detail", 1)
table([
    ["Feature", "Description"],
    ["Three-way AI summarization", "One PDF → Easy, Deep, and Fun summaries written in plain Markdown with LaTeX math support."],
    ["Timed quiz mode", "Customizable 5–20 question MCQ quiz, 30 s per question, immediate explanations, pausable timer."],
    ["Flashcards", "Auto-extracted cards from the summary with a 3D flip animation, 'Still Learning' / 'Mastered' marking, keyboard + touch navigation."],
    ["Exam Cram Sheet", "Compact one-page sheet: core takeaways, formulas, key terms, and exam pitfalls — printable."],
    ["Word Help", "Ask the AI to explain any word using the uploaded document as context."],
    ["Accounts & privacy", "Email + password login; each user's history is private; guests get an anonymous bucket."],
    ["Progress dashboard", "Averages, best score, accuracy, score-trend chart, attempt history table, and rank banner."],
    ["Study streak calendar", "Monthly calendar marking active study days with a running streak counter."],
    ["Rank system", "Beginner → Learner → Scholar → Master → Impossible tiers based on average score, with a progress bar."],
    ["Light & dark themes", "One-click theme switch; the whole UI (including icons) adapts automatically."],
    ["Installable PWA", "Works offline for the app shell, installable on phones/desktops, with app icons."],
    ["Fully responsive", "Layout adapts from small phones (~320 px) to large desktops."],
])

# ================= 9. AI INTEGRATION =================
heading("9. AI Integration (Gemini)", 1)
para(
    "The Gemini API is called only from the server, never from the browser, so the API key "
    "stays secret. The prompts instruct the model to reply strictly in JSON with fixed "
    "fields, which makes the responses machine-parseable and robust."
)
bullets([
    "Model chain: gemini-3.1-flash-lite (primary) with three fallback models if the primary is unavailable.",
    "Retry engine (gemini_retry.py): every AI call retries up to 4 times with a 3-second delay, then falls back to the next model.",
    "Busy handling: if all attempts fail, the user sees a friendly 'service is busy' message (HTTP 503), never a crash.",
    "Structured prompts: summaries are requested as {'easy', 'deep', 'fun'}; quiz questions as a numbered array with options, correct_answer, and explanation.",
])

# ================= 10. DATABASE DESIGN =================
heading("10. Database Design", 1)
para("The application uses two tables in a single SQLite file (quiz_history.db):")
heading("10.1 users table", 2)
table([
    ["Column", "Type", "Purpose"],
    ["id", "INTEGER PRIMARY KEY", "Unique user identifier"],
    ["email", "TEXT UNIQUE NOT NULL", "Login ID (stored lowercase)"],
    ["display_name", "TEXT", "Optional display name shown in the header"],
    ["password_hash", "TEXT NOT NULL", "Werkzeug PBKDF2 hash of the password (never the raw password)"],
    ["created_at", "TEXT", "Account creation timestamp"],
])
heading("10.2 quiz_results table", 2)
table([
    ["Column", "Type", "Purpose"],
    ["id", "INTEGER PRIMARY KEY", "Unique attempt identifier"],
    ["pdf_name", "TEXT", "Name of the PDF the quiz was taken on"],
    ["score / total", "INTEGER", "Correct answers / total questions"],
    ["percentage", "REAL", "Score percentage, recomputed server-side"],
    ["performance_message", "TEXT", "Grade title and message shown on the results card"],
    ["difficulty", "TEXT", "easy / medium / hard"],
    ["created_at", "TEXT", "Attempt timestamp"],
    ["user_id", "INTEGER", "Links the attempt to a user; NULL means a guest attempt"],
])
para(
    "Relationship: one user has many quiz attempts (user_id foreign key). All history "
    "queries filter by the signed-in user, so no user can ever see another user's data."
)

# ================= 11. API ENDPOINTS =================
heading("11. Backend API (Flask Routes)", 1)
table([
    ["Route", "Method", "Purpose"],
    ["/", "GET", "Serves the single-page application (login state rendered server-side)"],
    ["/signup, /api/signup", "POST", "Create an account and start the login session"],
    ["/login, /api/login", "POST", "Verify credentials and start the login session"],
    ["/logout, /api/logout", "POST", "Clear the login session"],
    ["/me, /api/me", "GET", "Report the currently signed-in user"],
    ["/summarize, /api/summarize", "POST", "Upload a PDF and receive the three AI summaries"],
    ["/word-help, /api/word-help", "POST", "Explain a word in the uploaded document's context"],
    ["/quiz/generate, /api/quiz/generate", "POST", "Generate a customizable quiz from the PDF"],
    ["/quiz/save, /api/quiz/save", "POST", "Save one completed quiz attempt (validates all fields)"],
    ["/quiz/history, /api/quiz/history", "GET", "List the user's past attempts (user-scoped)"],
    ["/quiz/stats, /api/quiz/stats", "GET", "Aggregate statistics + history in one response"],
    ["/quiz/reset, /api/quiz/reset", "POST", "Delete the user's own history only"],
    ["/health, /api/health", "GET", "Deployment health check (API key configured, database OK)"],
    ["/static/<file>", "GET", "Serves CSS, JavaScript, icons, manifest"],
    ["/sw.js", "GET", "Serves the PWA service worker with root scope"],
])
para(
    "Every data endpoint exists twice (with and without the /api prefix) so the project can "
    "be used both as a website and as an API by other programs."
)

# ================= 12. SECURITY =================
heading("12. Security Measures", 1)
bullets([
    "Password hashing: passwords are stored using Werkzeug's PBKDF2-SHA256 with random salt; no plain-text password exists anywhere.",
    "Session safety: login uses a signed HTTP-only cookie (30 days) — no password is stored in the browser.",
    "Per-user data isolation: every history/stats/reset query is scoped to the signed-in user; guests see only anonymous rows.",
    "XSS prevention: all AI and database text that reaches the page passes through DOMPurify or is created with safe DOM APIs (textContent) instead of raw HTML injection.",
    "Server-side validation: quiz saves validate score/total range, sanitize the PDF name, and recompute the percentage; bad input returns a clean 400 error.",
    "Anti-enumeration: unknown email and wrong password return the identical message, so attackers cannot discover which emails exist.",
    "Supply-chain integrity: every CDN library is version-pinned with an SRI hash, so a tampered script is rejected by the browser.",
    "API key secrecy: the Gemini key lives only in server environment variables and is never sent to the browser.",
])

# ================= 13. TESTING =================
heading("13. Testing", 1)
para(
    "The project ships with 38 automated unit tests (Python unittest) that run against an "
    "isolated temporary database, so real user data is never touched:"
)
table([
    ["Test file", "Covers"],
    ["test_app_route.py (5 tests)", "The homepage and public routes load correctly"],
    ["test_quiz_routes.py (10 tests)", "Quiz generation, saving with valid/invalid data, history listing, statistics, reset, and API error handling"],
    ["test_word_help.py (4 tests)", "The word-help endpoint and its validation"],
    ["test_gemini_retry.py", "The retry/fallback engine when the AI service fails"],
    ["test_auth.py (18 tests)", "Signup validation, duplicate emails, password hashing verification, wrong-password handling, per-user data isolation, reset scoping, session logout, and server-side rendering of the login state"],
])
para(
    "Additional manual and browser automation checks were performed throughout development: "
    "headless-Chrome layout checks at phone (320–375 px), tablet (768 px) and desktop "
    "(1440 px) widths, no-emoji-remaining audits, horizontal-overflow detection, and live "
    "probes of every API route."
)

# ================= 14. DEPLOYMENT =================
heading("14. Deployment", 1)
bullets([
    "The code lives on GitHub; Vercel automatically rebuilds and deploys on every push to main.",
    "Vercel runs the Flask app as serverless functions with a strict timeout, so Gemini calls are bounded by the retry engine (6 attempts max).",
    "Configuration: GEMINI_API_KEY is set as a secret environment variable in the hosting dashboard.",
    "Vercel is serverless, so the SQLite file lives in ephemeral /tmp storage: the database is temporary and resets on redeploy or cold start. This is fine for the demo; mount a persistent volume or move to Postgres in future if data must stick.",,
])

# ================= 15. FILE STRUCTURE =================
heading("15. Project File Structure", 1)
table([
    ["File / Folder", "Purpose"],
    ["app.py", "The Flask server: all routes, validation, Gemini calls, database, and auth logic"],
    ["gemini_retry.py", "Retry/fallback engine for all Gemini AI calls"],
    ["vercel.json, api/index.py", "Vercel deployment configuration and serverless entry point"],
    ["requirements.txt", "Python dependencies (flask, google-genai, werkzeug, etc.)"],
    ["templates/index.html", "The entire single-page UI (login, upload, results, quiz, modals, dashboard)"],
    ["static/script.js", "All frontend logic: uploads, quiz engine, dashboards, streaks, flashcards"],
    ["static/style.css", "Complete responsive styling (dark + light themes, phone layout)"],
    ["static/icons.js", "Reusable Lucide outline-icon helper used across the app"],
    ["static/pwa.js, static/sw.js, static/manifest.webmanifest", "Installable-app support (install button, offline service worker, app manifest)"],
    ["static/icons/", "App icons (192px, 512px, maskable, Apple touch)"],
    ["test_*.py", "The automated test suite (38 tests)"],
    ["SAVE STUDYSNAP.bat, START_PUBLIC_LINK.bat", "Local helper scripts (push to GitHub; share a public link)"],
])

# ================= 16. LIMITATIONS =================
heading("16. Limitations", 1)
bullets([
    "Quiz quality depends on the AI model; occasionally a question may be ambiguous.",
    "Only PDF documents are supported (the 30 MB limit covers most notes and papers).",
    "Requires an internet connection for all AI features; only the app shell works offline.",
    "A single shared instance; not designed for thousands of simultaneous users.",
    "There is no email-based password reset yet (passwords are hashed and cannot be recovered).",
])

# ================= 17. FUTURE ENHANCEMENTS =================
heading("17. Future Enhancements", 1)
bullets([
    "Support for DOCX, PPTX, and images in addition to PDF.",
    "'Sign in with Google' one-tap login.",
    "Email-based password recovery.",
    "Sharing selected summaries or scores with classmates.",
    "Teachers' dashboard: upload one PDF and track a whole class.",
    "Spaced-repetition scheduling for flashcards based on marked confidence.",
    "Multi-language summaries for regional-language students.",
])

# ================= 18. CONCLUSION =================
heading("18. Conclusion", 1)
para(
    "StudySnap demonstrates how a modern, lightweight web application can combine a Python "
    "backend, a responsive frontend, a relational database, and a large language model to "
    "solve an everyday student problem. The project covers the full software development "
    "life cycle — requirement analysis, design, implementation with security and responsive "
    "design in mind, automated and manual testing, and cloud deployment from version "
    "control. It delivers all of its planned features: three-mode AI summarization, timed "
    "quizzes, flashcards, a cheat sheet, word help, private user accounts, progress "
    "tracking, and a study streak system, all packaged as an installable app that runs well "
    "on both phone and desktop."
)

# ================= 19. REFERENCES =================
heading("19. References", 1)
bullets([
    "Flask documentation — https://flask.palletsprojects.com",
    "Google Gemini API (Python SDK) — https://ai.google.dev/gemini-api/docs",
    "Werkzeug security helpers (password hashing) — https://werkzeug.palletsprojects.com",
    "SQLite documentation — https://www.sqlite.org/docs.html",
    "MDN Web Docs — Progressive Web Apps, https://developer.mozilla.org/docs/Web/Progressive_web_apps",
    "Lucide icon set — https://lucide.dev",
    "Chart.js documentation — https://www.chartjs.org/docs",
    "KaTeX documentation — https://katex.org/docs",
    "Vercel deployment docs — https://vercel.com/docs",
])

out = r"C:\Antigravity\StudySnap\StudySnap_Project_Report.docx"
doc.save(out)
print("saved:", out)
