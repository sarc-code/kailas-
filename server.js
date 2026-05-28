const fs = require("fs");
const path = require("path");
const http = require("http");
const { execFile } = require("child_process");
const express = require("express");
const dotenv = require("dotenv");
const admin = require("firebase-admin");

dotenv.config();

const ROOT = __dirname;
const DATA_DIR = path.join(ROOT, "data");
const WEB_DB_PATH = path.join(DATA_DIR, "web_db.json");
const OLD_DB_PATH = path.join(DATA_DIR, "local_db.json");
const DIST_DIR = path.join(ROOT, "dist");

const PORT = Number(process.env.PORT || 5178);
const DATABASE_URL =
  process.env.FIREBASE_DATABASE_URL ||
  "https://attendance-1ec78-default-rtdb.asia-southeast1.firebasedatabase.app/";
const SERVICE_ACCOUNT_PATH = resolveProjectPath(
  process.env.FIREBASE_SERVICE_ACCOUNT || "firebase-service-account.json",
);

function resolveProjectPath(value) {
  if (!value) return "";
  return path.isAbsolute(value) ? value : path.join(ROOT, value);
}

function nowIso() {
  return new Date().toISOString();
}

function localDateId() {
  const date = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  return [
    date.getFullYear(),
    pad(date.getMonth() + 1),
    pad(date.getDate()),
    "_",
    pad(date.getHours()),
    pad(date.getMinutes()),
    pad(date.getSeconds()),
  ].join("");
}

function studentIdFromRoll(rollNumber) {
  return String(rollNumber || "")
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();
}

function normalizeStudent(student) {
  const item = { ...(student || {}) };
  item.student_id = item.student_id || studentIdFromRoll(item.roll_number);
  item.roll_number = item.roll_number || "";
  item.full_name = item.full_name || "";
  item.class_section = item.class_section || "";
  item.parent_phones = Array.isArray(item.parent_phones) ? item.parent_phones : [];
  item.notes = item.notes || "";
  item.active = item.active !== false;
  item.archived = item.archived === true;
  item.face_descriptors = Array.isArray(item.face_descriptors) ? item.face_descriptors : [];
  return item;
}

class LocalStore {
  constructor() {
    fs.mkdirSync(DATA_DIR, { recursive: true });
    if (!fs.existsSync(WEB_DB_PATH)) {
      const initial = fs.existsSync(OLD_DB_PATH)
        ? JSON.parse(fs.readFileSync(OLD_DB_PATH, "utf8"))
        : { students: {}, sessions: {}, message_logs: {} };
      if (initial.messages && !initial.message_logs) {
        initial.message_logs = initial.messages;
      }
      fs.writeFileSync(WEB_DB_PATH, JSON.stringify(initial, null, 2));
    }
  }

  load() {
    try {
      return JSON.parse(fs.readFileSync(WEB_DB_PATH, "utf8"));
    } catch (_error) {
      return { students: {}, sessions: {}, message_logs: {} };
    }
  }

  save(data) {
    fs.writeFileSync(WEB_DB_PATH, JSON.stringify(data, null, 2));
  }

  async listStudents(includeArchived = false) {
    const data = this.load();
    return Object.values(data.students || {})
      .map(normalizeStudent)
      .filter((student) => includeArchived || (student.active && !student.archived))
      .sort((a, b) => a.roll_number.localeCompare(b.roll_number, undefined, { numeric: true }));
  }

  async upsertStudent(input) {
    const data = this.load();
    const studentId = studentIdFromRoll(input.roll_number);
    const existing = normalizeStudent((data.students || {})[studentId] || {});
    const student = normalizeStudent({
      ...existing,
      ...input,
      student_id: studentId,
      created_at: existing.created_at || nowIso(),
      updated_at: nowIso(),
      active: existing.active !== false,
      archived: existing.archived === true,
    });
    data.students = data.students || {};
    data.students[studentId] = student;
    this.save(data);
    return student;
  }

  async archiveStudent(studentId, archived) {
    const data = this.load();
    const student = normalizeStudent((data.students || {})[studentId]);
    if (!student.student_id) throw new Error("Student not found");
    student.active = !archived;
    student.archived = archived;
    student.archived_at = archived ? nowIso() : null;
    student.updated_at = nowIso();
    data.students[studentId] = student;
    this.save(data);
    return student;
  }

  async deleteStudent(studentId) {
    const data = this.load();
    delete (data.students || {})[studentId];
    this.save(data);
  }

  async createSession(input) {
    const data = this.load();
    const sessionId = localDateId();
    const session = {
      session_id: sessionId,
      class_section: input.class_section || "",
      roster_ids: input.roster_ids || [],
      roster_count: input.roster_count || 0,
      status: "running",
      started_at: nowIso(),
      present_count: 0,
      absent_count: 0,
      attendance: {},
    };
    data.sessions = data.sessions || {};
    data.sessions[sessionId] = session;
    this.save(data);
    return session;
  }

  async listSessions() {
    const data = this.load();
    return Object.values(data.sessions || {})
      .map((session) => ({ ...session, attendance: undefined }))
      .sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)));
  }

  async markAttendance(sessionId, record) {
    const data = this.load();
    const session = data.sessions?.[sessionId];
    if (!session) throw new Error("Session not found");
    session.attendance = session.attendance || {};
    session.attendance[record.student_id] = {
      ...record,
      marked_at: nowIso(),
    };
    this.save(data);
    return session.attendance[record.student_id];
  }

  async endSession(sessionId, payload) {
    const data = this.load();
    const session = data.sessions?.[sessionId];
    if (!session) throw new Error("Session not found");
    Object.assign(session, {
      ...payload,
      status: "ended",
      ended_at: nowIso(),
    });
    this.save(data);
    return session;
  }

  async getAttendance(sessionId) {
    const data = this.load();
    const attendance = data.sessions?.[sessionId]?.attendance || {};
    return Object.values(attendance).sort((a, b) => {
      const status = String(a.status).localeCompare(String(b.status));
      return status || String(a.roll_number).localeCompare(String(b.roll_number), undefined, { numeric: true });
    });
  }

  async getAllAttendance() {
    const data = this.load();
    const result = {};
    for (const [sessionId, session] of Object.entries(data.sessions || {})) {
      result[sessionId] = {};
      const attendance = session.attendance || {};
      for (const [studentId, record] of Object.entries(attendance)) {
        result[sessionId][studentId] = record.status || "";
      }
    }
    return result;
  }

  async saveMessageLog(record) {
    const data = this.load();
    data.message_logs = data.message_logs || {};
    data.message_logs[`msg_${Date.now()}_${Math.random().toString(16).slice(2)}`] = {
      ...record,
      created_at: nowIso(),
    };
    this.save(data);
  }

  async reset() {
    const data = this.load();
    data.sessions = {};
    data.message_logs = {};
    this.save(data);
    const exportsDir = path.join(DATA_DIR, "exports");
    if (fs.existsSync(exportsDir)) {
      const files = fs.readdirSync(exportsDir);
      for (const file of files) {
        try {
          fs.unlinkSync(path.join(exportsDir, file));
        } catch (_e) {
          // ignore
        }
      }
    }
  }

  async getGatewayUrl() {
    const data = this.load();
    return data.gateway_url || "";
  }

  async setGatewayUrl(url) {
    const data = this.load();
    data.gateway_url = url || "";
    this.save(data);
  }
}

class FirebaseStore {
  constructor() {
    const serviceAccount = JSON.parse(fs.readFileSync(SERVICE_ACCOUNT_PATH, "utf8"));
    if (!admin.apps.length) {
      admin.initializeApp({
        credential: admin.credential.cert(serviceAccount),
        databaseURL: DATABASE_URL,
      });
    }
    this.root = admin.database().ref("/");
  }

  async listStudents(includeArchived = false) {
    const snap = await this.root.child("students").get();
    const students = Object.values(snap.val() || {}).map(normalizeStudent);
    return students
      .filter((student) => includeArchived || (student.active && !student.archived))
      .sort((a, b) => a.roll_number.localeCompare(b.roll_number, undefined, { numeric: true }));
  }

  async upsertStudent(input) {
    const studentId = studentIdFromRoll(input.roll_number);
    const ref = this.root.child("students").child(studentId);
    const snap = await ref.get();
    const existing = normalizeStudent(snap.val() || {});
    const student = normalizeStudent({
      ...existing,
      ...input,
      student_id: studentId,
      created_at: existing.created_at || nowIso(),
      updated_at: nowIso(),
      active: existing.active !== false,
      archived: existing.archived === true,
    });
    await ref.set(student);
    return student;
  }

  async archiveStudent(studentId, archived) {
    const payload = {
      active: !archived,
      archived,
      archived_at: archived ? nowIso() : null,
      updated_at: nowIso(),
    };
    await this.root.child("students").child(studentId).update(payload);
    const snap = await this.root.child("students").child(studentId).get();
    return normalizeStudent(snap.val());
  }

  async deleteStudent(studentId) {
    await this.root.child("students").child(studentId).remove();
  }

  async createSession(input) {
    const sessionId = localDateId();
    const session = {
      session_id: sessionId,
      class_section: input.class_section || "",
      roster_ids: input.roster_ids || [],
      roster_count: input.roster_count || 0,
      status: "running",
      started_at: nowIso(),
      present_count: 0,
      absent_count: 0,
      attendance: {},
    };
    await this.root.child("sessions").child(sessionId).set(session);
    return session;
  }

  async listSessions() {
    const snap = await this.root.child("sessions").get();
    return Object.values(snap.val() || {})
      .map((session) => ({ ...session, attendance: undefined }))
      .sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)));
  }

  async markAttendance(sessionId, record) {
    const payload = {
      ...record,
      marked_at: nowIso(),
    };
    await this.root
      .child("sessions")
      .child(sessionId)
      .child("attendance")
      .child(record.student_id)
      .set(payload);
    return payload;
  }

  async endSession(sessionId, payload) {
    const update = {
      ...payload,
      status: "ended",
      ended_at: nowIso(),
    };
    await this.root.child("sessions").child(sessionId).update(update);
    return update;
  }

  async getAttendance(sessionId) {
    const snap = await this.root.child("sessions").child(sessionId).child("attendance").get();
    return Object.values(snap.val() || {}).sort((a, b) => {
      const status = String(a.status).localeCompare(String(b.status));
      return status || String(a.roll_number).localeCompare(String(b.roll_number), undefined, { numeric: true });
    });
  }

  async getAllAttendance() {
    const snap = await this.root.child("sessions").get();
    const sessions = snap.val() || {};
    const result = {};
    for (const [sessionId, session] of Object.entries(sessions)) {
      result[sessionId] = {};
      const attendance = session.attendance || {};
      for (const [studentId, record] of Object.entries(attendance)) {
        result[sessionId][studentId] = record.status || "";
      }
    }
    return result;
  }

  async saveMessageLog(record) {
    await this.root.child("message_logs").push({
      ...record,
      created_at: nowIso(),
    });
  }

  async reset() {
    await this.root.child("sessions").remove();
  }

  async getGatewayUrl() {
    const snap = await this.root.child("gateway_url").get();
    return snap.val() || "";
  }

  async setGatewayUrl(url) {
    await this.root.child("gateway_url").set(url || "");
  }
}

function createStore() {
  if (fs.existsSync(SERVICE_ACCOUNT_PATH)) {
    try {
      return {
        backend: "firebase",
        status: "Connected to Firebase Realtime Database",
        store: new FirebaseStore(),
      };
    } catch (error) {
      return {
        backend: "local",
        status: `Firebase failed, using local storage: ${error.message}`,
        store: new LocalStore(),
      };
    }
  }
  return {
    backend: "local",
    status: `Firebase service account missing: ${SERVICE_ACCOUNT_PATH}`,
    store: new LocalStore(),
  };
}

async function sendSms(phone, message, gatewayUrl) {
  if (gatewayUrl) {
    try {
      const formattedPhone = String(phone || "").trim().replace(/\s+/g, "");

      // SimpleSMS Gateway expects exactly: { phone, message }
      const payload = {
        phone: formattedPhone,
        message: message,
      };

      const response = await new Promise((resolve, reject) => {
        try {
          const parsedUrl = new URL(gatewayUrl);
          const postData = JSON.stringify(payload);

          // If user entered just IP:port with no path, default to /send-sms
          let requestPath = parsedUrl.pathname;
          if (requestPath === "/" || requestPath === "") {
            requestPath = "/send-sms";
          }
          // Preserve any existing query params the user put in the URL
          const queryString = parsedUrl.search || "";

          const options = {
            hostname: parsedUrl.hostname,
            port: parsedUrl.port || (parsedUrl.protocol === "https:" ? 443 : 80),
            path: requestPath + queryString,
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "Content-Length": Buffer.byteLength(postData),
            },
            timeout: 15000,
            rejectUnauthorized: false,
          };

          const client = parsedUrl.protocol === "https:" ? require("https") : http;

          const req = client.request(options, (res) => {
            let data = "";
            res.setEncoding("utf8");
            res.on("data", (chunk) => {
              data += chunk;
            });
            res.on("end", () => {
              resolve({
                ok: res.statusCode >= 200 && res.statusCode < 300,
                status: res.statusCode,
                statusText: res.statusMessage,
                text: data,
              });
            });
          });

          req.on("timeout", () => {
            req.destroy();
            reject(new Error("Connection timed out — check that SimpleSMS app is running and phone is on same Wi-Fi"));
          });

          req.on("error", (err) => {
            reject(err);
          });

          req.write(postData);
          req.end();
        } catch (e) {
          reject(e);
        }
      });

      const responseText = response.text;

      if (response.ok) {
        return {
          success: true,
          detail: `SMS sent via gateway (${response.status}): ${responseText || "OK"}`,
        };
      } else {
        return {
          success: false,
          detail: `Gateway returned error ${response.status}: ${responseText || response.statusText}`,
        };
      }
    } catch (error) {
      return {
        success: false,
        detail: `Cannot reach gateway: ${error.message}`,
      };
    }
  }

  const mode = String(process.env.SMS_MODE || "console").toLowerCase();
  if (mode !== "adb") {
    return {
      success: true,
      detail: `Console SMS to ${phone}: ${message}`,
    };
  }

  const adbPath = process.env.ADB_PATH || "adb";
  const autoSend = ["1", "true", "yes", "y"].includes(String(process.env.ADB_AUTO_SEND || "").toLowerCase());

  function run(args) {
    return new Promise((resolve) => {
      execFile(adbPath, args, { timeout: 20000 }, (error, stdout, stderr) => {
        resolve({ error, stdout, stderr });
      });
    });
  }

  const devices = await run(["devices"]);
  if (devices.error || !devices.stdout.includes("\tdevice")) {
    return { success: false, detail: "No authorized Android phone found in adb devices." };
  }
  const started = await run([
    "shell",
    "am",
    "start",
    "-a",
    "android.intent.action.SENDTO",
    "-d",
    `sms:${phone}`,
    "--es",
    "sms_body",
    message,
  ]);
  if (started.error) {
    return { success: false, detail: started.stderr || started.error.message };
  }
  if (autoSend) {
    await run(["shell", "input", "keyevent", "22"]);
    await run(["shell", "input", "keyevent", "66"]);
    return { success: true, detail: "Opened SMS app and tried automatic send." };
  }
  return { success: true, detail: "Opened SMS compose screen on connected phone." };
}

const state = createStore();
const app = express();

app.use(express.json({ limit: "25mb" }));

function asyncRoute(handler) {
  return (req, res) => {
    Promise.resolve(handler(req, res)).catch((error) => {
      console.error(error);
      res.status(500).json({ error: error.message || "Unexpected server error" });
    });
  };
}

app.post("/api/login", (req, res) => {
  const username = String(req.body.username || "").trim();
  const password = String(req.body.password || "");
  const ok =
    username === String(process.env.ADMIN_USERNAME || "admin") &&
    password === String(process.env.ADMIN_PASSWORD || "admin123");
  res.json({ ok });
});

app.get("/api/status", asyncRoute(async (_req, res) => {
  const students = await state.store.listStudents(true);
  const sessions = await state.store.listSessions();
  const gatewayUrl = await state.store.getGatewayUrl();
  res.json({
    backend: state.backend,
    status: state.status,
    smsMode: gatewayUrl ? "gateway" : (process.env.SMS_MODE || "console"),
    firebaseDatabaseUrl: DATABASE_URL,
    activeStudents: students.filter((student) => student.active && !student.archived).length,
    archivedStudents: students.filter((student) => !student.active || student.archived).length,
    sessions: sessions.length,
  });
}));

app.get("/api/students", asyncRoute(async (req, res) => {
  res.json(await state.store.listStudents(req.query.includeArchived === "true"));
}));

app.post("/api/students", asyncRoute(async (req, res) => {
  const payload = req.body;
  if (!payload.roll_number || !payload.full_name) {
    res.status(400).json({ error: "Roll number and name are required." });
    return;
  }
  res.json(await state.store.upsertStudent(payload));
}));

app.patch("/api/students/:id/archive", asyncRoute(async (req, res) => {
  res.json(await state.store.archiveStudent(req.params.id, Boolean(req.body.archived)));
}));

app.delete("/api/students/:id", asyncRoute(async (req, res) => {
  await state.store.deleteStudent(req.params.id);
  res.json({ ok: true });
}));

app.get("/api/sessions", asyncRoute(async (_req, res) => {
  res.json(await state.store.listSessions());
}));

app.post("/api/sessions", asyncRoute(async (req, res) => {
  res.json(await state.store.createSession(req.body || {}));
}));

app.get("/api/sessions/:id/attendance", asyncRoute(async (req, res) => {
  res.json(await state.store.getAttendance(req.params.id));
}));

app.get("/api/reports/attendance-sheet", asyncRoute(async (_req, res) => {
  res.json(await state.store.getAllAttendance());
}));

app.post("/api/system/reset", asyncRoute(async (_req, res) => {
  await state.store.reset();
  res.json({ ok: true });
}));

app.post("/api/sessions/:id/attendance", asyncRoute(async (req, res) => {
  res.json(await state.store.markAttendance(req.params.id, req.body));
}));

app.patch("/api/sessions/:id/end", asyncRoute(async (req, res) => {
  res.json(await state.store.endSession(req.params.id, req.body || {}));
}));

app.get("/api/system/gateway-url", asyncRoute(async (_req, res) => {
  const url = await state.store.getGatewayUrl();
  res.json({ gateway_url: url });
}));

app.post("/api/system/gateway-url", asyncRoute(async (req, res) => {
  let { gateway_url } = req.body;
  gateway_url = (gateway_url || "").trim();
  if (gateway_url && !/^https?:\/\//i.test(gateway_url)) {
    gateway_url = "http://" + gateway_url;
  }
  await state.store.setGatewayUrl(gateway_url);
  res.json({ ok: true });
}));




app.post("/api/sms", asyncRoute(async (req, res) => {
  const { student, phone, message, session_id } = req.body;
  const gatewayUrl = await state.store.getGatewayUrl();
  const result = await sendSms(phone, message, gatewayUrl);
  await state.store.saveMessageLog({
    session_id,
    student_id: student?.student_id || "",
    roll_number: student?.roll_number || "",
    full_name: student?.full_name || "",
    phone,
    message,
    provider: gatewayUrl ? "gateway" : (process.env.SMS_MODE || "console"),
    success: result.success,
    detail: result.detail,
  });
  res.json(result);
}));

if (fs.existsSync(DIST_DIR)) {
  app.use(express.static(DIST_DIR));
  app.get(/.*/, (_req, res) => {
    res.sendFile(path.join(DIST_DIR, "index.html"));
  });
} else {
  app.get("/", (_req, res) => {
    res.send("Build the frontend first with npm run build.");
  });
}

app.listen(PORT, "127.0.0.1", () => {
  console.log(`Attendance Manager running at http://127.0.0.1:${PORT}`);
  console.log(state.status);
});
