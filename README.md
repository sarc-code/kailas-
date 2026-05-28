# Attendance Manager

Modern Node + React product for student attendance operations:

- Create and manage student profiles with roll number, class, parent phone numbers, notes, and multiple webcam face samples.
- Archive, restore, and permanently delete student profiles.
- Store profiles, sessions, attendance, and message logs in Firebase Realtime Database.
- Start class-filtered attendance sessions, recognize students from the webcam, and show roll number + name.
- Manually correct attendance during a live session.
- View session history, inspect attendance records, resend absent alerts, and export CSV reports.
- When the session ends, mark missing students absent and send/open SMS alerts for parents.

## Setup

```powershell
npm install
copy .env.example .env
```

Edit `.env`.

Default first login:

```text
Username: admin
Password: admin123
```

Change it in `.env`:

```text
ADMIN_USERNAME=admin
ADMIN_PASSWORD=admin123
```

## Firebase

1. Create a Firebase project.
2. Open **Realtime Database** and create a database.
3. Go to **Project settings > Service accounts**.
4. Generate a new private key JSON.
5. Either save it in this project folder as:

```text
firebase-service-account.json
```

Or put the full JSON path in `.env`:

```text
FIREBASE_SERVICE_ACCOUNT=firebase-service-account.json
FIREBASE_DATABASE_URL=https://attendance-1ec78-default-rtdb.asia-southeast1.firebasedatabase.app/
```

If this is not configured, the app opens in local mode using `data/web_db.json`.

## Details Needed From You

For Firebase:

- The Firebase service account JSON file, saved locally. Do not paste the private key into chat.
- Confirmation that Realtime Database is enabled in that Firebase project.
- The admin login username and password you want, or use `admin` / `admin123`.

For Jio SMS:

- Confirm your Jio SIM is inside an Android phone.
- Confirm USB debugging is enabled and `adb devices` shows the phone as `device`.
- Tell me if `adb` works directly in PowerShell, or give the full `adb.exe` path.
- Choose SMS behavior: compose screen only with manual tap, or try automatic send.

## Jio SMS Sending

Personal Jio numbers do not provide a normal PC SMS API. This project supports the practical demo route: use your Android phone that has the Jio SIM.

1. Install Android platform tools so `adb` works in PowerShell.
2. Enable **Developer options > USB debugging** on the phone.
3. Connect the phone by USB and approve the computer.
4. Check:

```powershell
adb devices
```

5. In `.env`, set:

```text
SMS_MODE=adb
ADB_AUTO_SEND=false
```

With `ADB_AUTO_SEND=false`, the app opens the SMS compose screen on your phone and you tap send. This is the safest for a live demo. `ADB_AUTO_SEND=true` tries to press send automatically, but Android SMS apps handle buttons differently, so test before presenting.

For testing without sending real SMS, keep:

```text
SMS_MODE=console
```

## Run

```powershell
.\START_PROJECT.bat
```

The launcher installs Node packages if needed, builds the web app, starts the local server, and opens the browser.

## Product Flow

1. Open **Students**.
2. Enter roll number, name, class, and parent number.
3. Click **Open Camera**, then **Capture Samples**, and wait while it captures face embeddings.
4. Click **Save Profile**.
5. Open **Live Attendance**, choose a class or **All classes**, and click **Start Session**.
6. When a registered student appears steadily, their roll number and name are shown and marked present.
7. Use **Manual Present** or **Manual Absent** for corrections.
8. Click **End Session** to finalize absentees and send/open parent SMS alerts.
9. Open **Reports** to view history, export a session CSV, or resend absent alerts.

For better recognition, re-capture profiles that were created before multi-sample capture was added. The app now uses a stricter threshold and waits for the same student for several frames before marking present.

## Daily Operation

- Keep student profiles active for current students.
- Use **Archive / Restore** instead of permanent delete when a student leaves or changes batch.
- Permanent delete is available, but archive is safer because older reports remain understandable.
- If the camera marks someone incorrectly, select the student in the roster and use manual correction immediately.
- CSV exports download from the browser.

## Firebase Realtime Database Paths

- `students`
- `sessions`
- `sessions/{session_id}/attendance`
- `message_logs`
