"""
PhishGuard - Flask Backend (backend.py)
========================================
Serves the ML model predictions via REST API.
Loads model once at startup for fast response times.

Run:
    python3 backend/backend.py

Endpoints:
    GET  /            → Serves the frontend HTML
    POST /predict     → Classifies email text
    GET  /health      → System health check
    GET  /stats       → Session statistics
"""

import os
import re
import json
import time
import joblib
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory, Response

# ─────────────────────────────────────────────────────────────
# APP SETUP
# ─────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.join(BASE_DIR, "..")

app = Flask(__name__, static_folder=os.path.join(ROOT_DIR, "frontend"))

# ─────────────────────────────────────────────────────────────
# LOAD MODEL ONCE AT STARTUP
# ─────────────────────────────────────────────────────────────
MODEL_PATH      = os.path.join(ROOT_DIR, "models", "email_detector_model.pkl")
VECTORIZER_PATH = os.path.join(ROOT_DIR, "models", "tfidf_vectorizer.pkl")
METADATA_PATH   = os.path.join(ROOT_DIR, "models", "model_metadata.json")

print("[PhishGuard] Loading model artifacts...")
model     = joblib.load(MODEL_PATH)
vectorizer = joblib.load(VECTORIZER_PATH)
with open(METADATA_PATH) as f:
    metadata = json.load(f)
print(f"[PhishGuard] Model loaded: {metadata['model_name']} | Accuracy: {metadata['accuracy']}")

# Session counters
session_stats = {"scanned": 0, "ham": 0, "spam": 0, "phishing": 0, "start_time": datetime.now().isoformat()}

# ─────────────────────────────────────────────────────────────
# SIGNAL WORD DICTIONARIES (for highlighting)
# ─────────────────────────────────────────────────────────────
SPAM_WORDS = [
    "free","win","winner","prize","congratulations","urgent","limited time",
    "click here","verify","account suspended","confirm your","update your",
    "credit card","password","social security","expire","expires",
    "unsubscribe","bulk","offer","deal","discount","cash","earn","income",
    "million","dollar","investment","guarantee","risk free","no obligation",
    "selected","promotion","buy now","order now","call now","subscribe","cheap",
    "double your","make money","work from home","extra income","increase sales",
    "marketing","special offer","exclusive","reward","claim","refund",
    "invoice","attachment","download","selected","pre-approved","pre approved",
    "lose weight","act now","no experience","100 percent","no credit check",
    "passive income","proven system","secret formula","hot singles",
]

PHISH_WORDS = [
    "verify your account","click the link","update payment","unusual activity",
    "sign in immediately","account will be closed","confirm identity",
    "billing information","enter your credentials","login details","access suspended",
    "security alert","unusual sign in","paypal","apple id","microsoft account",
    "google account","amazon account","your package","tax refund","irs",
    "bank of america","chase","wells fargo","citibank","hdfc","barclays","hsbc",
    "reset your password","change your password","account locked","verify now",
    "account has been","suspended","compromised","unauthorized","failed to process",
    "re-verify","re verify","confirm your account","enter your","your credentials",
    "social security number","credit card number","routing number","account number",
    "card number","date of birth","one-time pin","one time pin",
]

HAM_WORDS = [
    "meeting","schedule","regards","sincerely","please find","attached",
    "per our","following up","thank you","best regards","kind regards",
    "let me know","team","project","update","report","quarterly","weekly",
    "discussion","agenda","conference","zoom","feedback","review","deadline",
    "task","completed","hello","dear","good morning","afternoon","evening",
    "colleague","department","office","approved","confirmed","booking",
    "reservation","appointment","reminder","receipt","invoice approved",
    "payment processed","performance review","compliance","helpdesk",
]

# ─────────────────────────────────────────────────────────────
# TEXT PREPROCESSING (mirrors training)
# ─────────────────────────────────────────────────────────────
def preprocess(text):
    if not isinstance(text, str):
        return ""
    text = text.lower()
    text = re.sub(r'http\S+|www\S+|https\S+', ' url ', text, flags=re.MULTILINE)
    text = re.sub(r'\S+@\S+', ' email ', text)
    text = re.sub(r'\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b', ' phone ', text)
    text = re.sub(r'\$[\d,]+', ' money ', text)
    text = re.sub(r'#\d+', ' id ', text)
    text = re.sub(r'[^a-z\s]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def find_signal_words(text):
    """Find which signal words appear in the text."""
    lower = text.lower()
    found_spam  = [w for w in SPAM_WORDS  if w in lower]
    found_phish = [w for w in PHISH_WORDS if w in lower]
    found_ham   = [w for w in HAM_WORDS   if w in lower]
    return found_spam, found_phish, found_ham

def get_confidence(label, text):
    """Estimate confidence based on signal word density."""
    spam_n, phish_n, ham_n = find_signal_words(text)
    if label == "phishing":
        base = 70 + min(25, len(phish_n) * 4)
    elif label == "spam":
        base = 65 + min(25, len(spam_n) * 3)
    else:
        base = 65 + min(25, len(ham_n) * 3 - len(spam_n) * 2)
    return max(55, min(98, int(base)))

# ─────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(os.path.join(ROOT_DIR, "frontend"), "index.html")

@app.route("/health")
def health():
    return jsonify({
        "status": "online",
        "model": metadata["model_name"],
        "accuracy": metadata["accuracy"],
        "uptime_since": session_stats["start_time"],
        "total_scanned": session_stats["scanned"],
    })

@app.route("/stats")
def stats():
    return jsonify(session_stats)

@app.route("/predict", methods=["POST"])
def predict():
    start = time.time()

    data = request.get_json(silent=True) or {}
    subject = data.get("subject", "")
    body    = data.get("body", "")

    if not body or not body.strip():
        return jsonify({"error": "Email body is required"}), 400

    full_text  = f"{subject} {body}".strip()
    clean_text = preprocess(full_text)

    # Model prediction
    features = vectorizer.transform([clean_text])
    label    = model.predict(features)[0]

    # Signal words
    spam_words, phish_words, ham_words = find_signal_words(full_text)

    # Confidence
    confidence = get_confidence(label, full_text)

    # Update session counters
    session_stats["scanned"] += 1
    session_stats[label]     += 1

    elapsed_ms = round((time.time() - start) * 1000, 2)

    # Result messages
    messages = {
        "ham": "This email appears to be legitimate. No significant spam or phishing signals were detected. The content aligns with typical professional communication patterns.",
        "spam": "This email has been flagged as SPAM. It contains multiple unsolicited or marketing content indicators. Do not click any links or download attachments.",
        "phishing": "⚠ WARNING: This email shows strong phishing characteristics. It may be attempting to steal your credentials or financial data. Do NOT click any links or provide any personal information.",
    }

    return jsonify({
        "label": label,
        "confidence": confidence,
        "message": messages[label],
        "signal_words": {
            "spam":     spam_words[:10],
            "phishing": phish_words[:10],
            "ham":      ham_words[:8],
        },
        "stats": {
            "scanned":  session_stats["scanned"],
            "ham":      session_stats["ham"],
            "spam":     session_stats["spam"],
            "phishing": session_stats["phishing"],
        },
        "response_ms": elapsed_ms,
    })

# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("[PhishGuard] Server starting on http://localhost:5000")
    app.run(debug=True, host="0.0.0.0", port=5000)
