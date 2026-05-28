import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FACE_DIR = DATA_DIR / "faces"
LOCAL_DB_PATH = DATA_DIR / "local_db.json"

DEFAULT_FIREBASE_SERVICE_ACCOUNT = BASE_DIR / "firebase-service-account.json"
FIREBASE_SERVICE_ACCOUNT = os.getenv("FIREBASE_SERVICE_ACCOUNT", "").strip()
if FIREBASE_SERVICE_ACCOUNT:
    service_account_path = Path(FIREBASE_SERVICE_ACCOUNT)
    if not service_account_path.is_absolute():
        service_account_path = BASE_DIR / service_account_path
    FIREBASE_SERVICE_ACCOUNT = str(service_account_path)
elif DEFAULT_FIREBASE_SERVICE_ACCOUNT.exists():
    FIREBASE_SERVICE_ACCOUNT = str(DEFAULT_FIREBASE_SERVICE_ACCOUNT)
FIREBASE_DATABASE_URL = os.getenv(
    "FIREBASE_DATABASE_URL",
    "https://attendance-1ec78-default-rtdb.asia-southeast1.firebasedatabase.app/",
).strip()

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123").strip()

CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))
FACE_CONFIDENCE_THRESHOLD = float(os.getenv("FACE_CONFIDENCE_THRESHOLD", "45"))
FACE_SAMPLE_COUNT = int(os.getenv("FACE_SAMPLE_COUNT", "12"))
RECOGNITION_STABLE_FRAMES = int(os.getenv("RECOGNITION_STABLE_FRAMES", "5"))

SMS_MODE = os.getenv("SMS_MODE", "console").strip().lower()
ADB_PATH = os.getenv("ADB_PATH", "adb").strip()
ADB_AUTO_SEND = os.getenv("ADB_AUTO_SEND", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "y",
}
