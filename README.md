# StudySnap - AI-Powered PDF Study Companion

StudySnap is an AI-powered web application that converts static PDF documents into interactive study material. A student uploads a PDF, and Google's Gemini AI generates summaries (Easy, Deep, Fun), builds timed multiple-choice quizzes, produces flashcards, and prepares an exam cram sheet. 

**Live Demo:** [https://studysnap-navy.vercel.app/](https://studysnap-navy.vercel.app/)

## 🚀 Tech Stack
*   **Backend:** Python, Flask, Gunicorn
*   **Frontend:** HTML5, CSS3, Vanilla JavaScript
*   **Database:** SQLite (Serverless single-file database)
*   **AI Engine:** Google Gemini API (google-genai SDK)
*   **Security:** Werkzeug (PBKDF2 password hashing), DOMPurify (XSS prevention)
*   **Deployment:** Render / Vercel, GitHub

## ✨ Key Features
*   **Three-way AI Summarization:** Easy, Deep, and Fun modes.
*   **Timed Quiz Mode:** Customizable 5-20 question MCQ quiz with immediate explanations.
*   **Flashcards & Cram Sheets:** Auto-extracted cards and printable exam sheets.
*   **Progress Dashboard:** Track scores, accuracy, and study streaks.
*   **Secure Accounts:** Private user data isolation and secure password storage.

## 🧪 Testing
The project ships with **38 automated unit tests** (Python `unittest`) covering authentication, quiz routes, AI retry logic, and API error handling.

## 🛠️ Local Setup
1. Clone the repo: `git clone https://github.com/jatinverma25/studysnap.git`
2. Install dependencies: `pip install -r requirements.txt`
3. Set your environment variable: `GEMINI_API_KEY="your_api_key_here"`
4. Run the app: `python app.py`
