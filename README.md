# Smart AI-Based E-Waste Reverse Vending Machine

YOLOv8, FastAPI, MongoDB and ESP32. Identifies six e-waste categories and awards Green Points after admin verification.

## Run
1. Install Python and MongoDB, and start MongoDB.
2. Copy your trained weights to `backend/best.pt`.
3. Run:

       pip install -r backend/requirements.txt
       uvicorn main:app --app-dir backend

4. Open http://127.0.0.1:8000

## Settings (environment variables)
`MONGO_URI`, `ADMIN_EMAIL` (default admin@example.com), `MODEL_PATH`, `SERIAL_PORT` (e.g. COM3).
Register with the admin email to get the verification panel.

## Notes
- OTP is a demo: it prints in the server console.
- Condition is chosen by the user. Points and values are sample rules in `main.py`.

## Push to GitHub
    git init
    git add .
    git commit -m "E-waste reverse vending machine"
    git branch -M main
    git remote add origin <your-repo-url>
    git push -u origin main
