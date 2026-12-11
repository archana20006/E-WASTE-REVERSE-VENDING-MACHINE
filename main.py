import hashlib, io, os, secrets, time
from pathlib import Path

from bson import ObjectId
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel
from pymongo import MongoClient, ReturnDocument

ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = Path(os.getenv("MODEL_PATH", ROOT / "backend" / "best.pt"))
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com").lower()
SERIAL_PORT = os.getenv("SERIAL_PORT")  # e.g. COM3; leave unset without hardware
MIN_CONF = 0.60

# Sample reward rules: (green points, estimated value in INR). Change as needed.
RULES = {"bluetooth": (20, 50), "camera": (60, 200), "charger": (15, 30),
         "earphone": (10, 20), "fan": (40, 120), "smartwatch": (50, 150)}
CONDITION = {"working": 1.0, "damaged": 0.6, "dead": 0.3}  # chosen by user, not by AI

db = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017")).ewaste
app = FastAPI(title="E-Waste RVM")
model = board = None


class Account(BaseModel):
    email: str
    password: str


class Otp(BaseModel):
    email: str
    otp: str


def hashed(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()


def current_user(authorization: str = Header("")):
    token = authorization.removeprefix("Bearer ")
    session = db.sessions.find_one({"token": token, "expires": {"$gt": time.time()}})
    if not session:
        raise HTTPException(401, "Please log in again")
    return session["email"]


def admin_user(email: str = Depends(current_user)):
    if email != ADMIN_EMAIL:
        raise HTTPException(403, "Admin only")
    return email


def conveyor(command: bytes):
    global board
    if not SERIAL_PORT:
        return
    try:
        if board is None:
            import serial
            board = serial.Serial(SERIAL_PORT, 115200, timeout=1)
            time.sleep(2)  # ESP32 resets when the port opens
        board.write(command)
    except Exception as e:
        board = None
        print("Conveyor error:", e)


@app.post("/api/register")
def register(a: Account):
    email = a.email.strip().lower()
    if "@" not in email or len(a.password) < 6:
        raise HTTPException(400, "Enter a valid email and a password of 6+ characters")
    if db.users.find_one({"email": email, "verified": True}):
        raise HTTPException(400, "Account already exists. Log in instead")
    salt, otp = secrets.token_hex(16), f"{secrets.randbelow(10**6):06d}"
    db.users.update_one({"email": email}, {"$set": {
        "salt": salt, "password": hashed(a.password, salt), "verified": False,
        "otp": otp, "otp_expires": time.time() + 300, "attempts": 0}}, upsert=True)
    print(f"[DEMO OTP] {email}: {otp}")  # replace with an email/SMS service
    return {"message": "OTP created. Check the server console"}


@app.post("/api/verify")
def verify(o: Otp):
    email = o.email.strip().lower()
    user = db.users.find_one_and_update({"email": email, "verified": False},
                                        {"$inc": {"attempts": 1}})
    if (not user or user["attempts"] >= 5 or time.time() > user["otp_expires"]
            or o.otp != user["otp"]):
        raise HTTPException(400, "Invalid or expired OTP. Register again for a new one")
    db.users.update_one({"email": email}, {"$set": {"verified": True}, "$unset": {"otp": ""}})
    return {"message": "Verified. You can log in now"}


@app.post("/api/login")
def login(a: Account):
    email = a.email.strip().lower()
    user = db.users.find_one({"email": email, "verified": True})
    if not user or not secrets.compare_digest(user["password"], hashed(a.password, user["salt"])):
        raise HTTPException(401, "Wrong email or password")
    token = secrets.token_urlsafe(32)
    db.sessions.insert_one({"token": token, "email": email, "expires": time.time() + 86400})
    return {"token": token, "admin": email == ADMIN_EMAIL}


@app.post("/api/predict")
def predict(file: UploadFile = File(...), condition: str = Form("working"),
            email: str = Depends(current_user)):
    global model
    data = file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "Image must be under 5 MB")
    if condition not in CONDITION:
        raise HTTPException(400, "Unknown condition")
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        raise HTTPException(400, "That file is not a readable image")
    if model is None:
        if not MODEL_PATH.exists():
            raise HTTPException(503, "Model missing: copy your trained best.pt into backend/")
        from ultralytics import YOLO
        model = YOLO(str(MODEL_PATH))
    result = model(image, verbose=False)[0]
    if not len(result.boxes):
        raise HTTPException(422, "No item detected. Try a clearer photo")
    box = max(result.boxes, key=lambda b: float(b.conf))
    label, conf = result.names[int(box.cls)], float(box.conf)
    key = next((k for k in RULES if k in label.lower().replace(" ", "")), None)
    if not key:
        raise HTTPException(422, f"'{label}' is not an accepted category")
    points, value = RULES[key]
    item = {"email": email, "label": label, "confidence": round(conf, 3),
            "condition": condition, "value": round(value * CONDITION[condition]),
            "points": points, "status": "detected", "low_confidence": conf < MIN_CONF,
            "created": time.time()}
    item_id = str(db.items.insert_one(item).inserted_id)
    item.pop("_id")
    return {**item, "id": item_id, "box": box.xyxyn[0].tolist()}


def move(item_id, old, new, extra=None):
    """Atomic status change, so one item can never be rewarded twice."""
    if not ObjectId.is_valid(item_id):
        raise HTTPException(404, "Item not found")
    item = db.items.find_one_and_update(
        {"_id": ObjectId(item_id), "status": old, **(extra or {})},
        {"$set": {"status": new}}, return_document=ReturnDocument.AFTER)
    if not item:
        raise HTTPException(409, "Item was already processed")
    return item


@app.post("/api/items/{item_id}/submit")
def submit(item_id: str, email: str = Depends(current_user)):
    move(item_id, "detected", "pending", {"email": email})
    conveyor(b"1")
    return {"message": "Submitted for verification"}


@app.post("/api/admin/items/{item_id}/{action}")
def review(item_id: str, action: str, _: str = Depends(admin_user)):
    if action not in ("approve", "reject"):
        raise HTTPException(404, "Unknown action")
    move(item_id, "pending", "approved" if action == "approve" else "rejected")
    if action == "reject":
        conveyor(b"0")
    return {"message": action}


def rows(query):
    found = db.items.find(query).sort("created", -1).limit(50)
    return [{**{k: v for k, v in r.items() if k != "_id"}, "id": str(r["_id"])} for r in found]


@app.get("/api/history")
def history(email: str = Depends(current_user)):
    points = sum(r["points"] for r in db.items.find({"email": email, "status": "approved"}))
    return {"points": points, "items": rows({"email": email, "status": {"$ne": "detected"}})}


@app.get("/api/admin")
def dashboard(_: str = Depends(admin_user)):
    return {"users": db.users.count_documents({"verified": True}),
            "recycled": db.items.count_documents({"status": "approved"}),
            "pending": rows({"status": "pending"})}


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
