import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import * as faceapi from "face-api.js";
import {
  Archive,
  BarChart3,
  Camera,
  CheckCircle2,
  Download,
  History,
  Loader2,
  LogIn,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  Settings2,
  ShieldCheck,
  Trash2,
  UserRound,
  Users,
  Video,
  XCircle,
} from "lucide-react";
import "./styles.css";

const AUTH_KEY = "attendance-manager-auth";
const DEFAULT_THRESHOLD = 0.68;
const DEFAULT_STABLE_FRAMES = 3;
const SAMPLE_TARGET = 8;

function detectorOptions() {
  return new faceapi.TinyFaceDetectorOptions({
    inputSize: 320,
    scoreThreshold: 0.32,
  });
}

function cls(...parts) {
  return parts.filter(Boolean).join(" ");
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || "Request failed");
  }
  return data;
}

function toDescriptorArray(descriptor) {
  return Array.from(descriptor).map((value) => Number(value.toFixed(6)));
}

function distance(a, b) {
  let sum = 0;
  for (let index = 0; index < a.length; index += 1) {
    const diff = a[index] - b[index];
    sum += diff * diff;
  }
  return Math.sqrt(sum);
}

function bestMatchForDescriptor(descriptor, roster, threshold) {
  const candidates = [];
  for (const student of roster) {
    const descriptors = student.face_descriptors || [];
    let studentBest = null;
    for (const saved of descriptors) {
      if (!saved || saved.length !== descriptor.length) continue;
      const score = distance(descriptor, saved);
      if (!studentBest || score < studentBest.score) {
        studentBest = { student, score };
      }
    }
    if (studentBest) candidates.push(studentBest);
  }
  candidates.sort((a, b) => a.score - b.score);
  const best = candidates[0];
  const second = candidates[1];
  if (!best || best.score > threshold) {
    return { student: null, score: best?.score ?? null };
  }
  if (second && best.score > 0.58 && second.score - best.score < 0.035) {
    return { student: null, score: best.score, ambiguous: true };
  }
  return best;
}

function csvEscape(value) {
  const text = String(value ?? "");
  if (/[",\n]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

function downloadCsv(filename, rows) {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const csv = [
    headers.join(","),
    ...rows.map((row) => headers.map((header) => csvEscape(row[header])).join(",")),
  ].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function formatSessionDateTime(isoString) {
  try {
    const date = isoString ? new Date(isoString) : new Date();
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const day = date.getDate();
    const month = months[date.getMonth()];
    const year = date.getFullYear();
    const dateStr = `${day} ${month} ${year}`;
    const timeStr = date.toLocaleTimeString("en-US", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
    return { dateStr, timeStr };
  } catch (e) {
    const now = new Date();
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const day = now.getDate();
    const month = months[now.getMonth()];
    const year = now.getFullYear();
    const dateStr = `${day} ${month} ${year}`;
    const timeStr = now.toLocaleTimeString("en-US", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
    return { dateStr, timeStr };
  }
}

function Login({ onLogin }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const result = await api("/api/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      if (!result.ok) {
        setError("Invalid username or password.");
        return;
      }
      localStorage.setItem(AUTH_KEY, "true");
      onLogin();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login-shell">
      <section className="login-panel">
        <div className="brand-mark">
          <ShieldCheck size={30} />
        </div>
        <h1>Attendance Manager</h1>
        <p>Secure operator access for live attendance operations.</p>
        <form onSubmit={submit} className="login-form">
          <label>
            Username
            <input value={username} onChange={(event) => setUsername(event.target.value)} />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoFocus
            />
          </label>
          {error && <div className="form-error">{error}</div>}
          <button type="submit" className="primary-btn" disabled={loading}>
            {loading ? <Loader2 className="spin" size={18} /> : <LogIn size={18} />}
            Login
          </button>
        </form>
      </section>
    </main>
  );
}

function Metric({ label, value, tone }) {
  return (
    <div className={cls("metric", tone)}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function AppShell() {
  const [view, setView] = useState("dashboard");
  const [status, setStatus] = useState(null);
  const [students, setStudents] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [records, setRecords] = useState([]);
  const [selectedSession, setSelectedSession] = useState(null);
  const [toast, setToast] = useState("");
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const [modelError, setModelError] = useState("");
  const [gatewayOpen, setGatewayOpen] = useState(false);
  const [gatewayUrl, setGatewayUrl] = useState("");
  const [saving, setSaving] = useState(false);


  async function loadModels() {
    if (modelsLoaded) return;
    setModelError("");
    try {
      await Promise.all([
        faceapi.nets.tinyFaceDetector.loadFromUri("/models"),
        faceapi.nets.faceLandmark68Net.loadFromUri("/models"),
        faceapi.nets.faceRecognitionNet.loadFromUri("/models"),
      ]);
      setModelsLoaded(true);
    } catch (err) {
      setModelError(err.message);
    }
  }

  async function refreshAll() {
    const [nextStatus, nextStudents, nextSessions, gatewayRes] = await Promise.all([
      api("/api/status"),
      api("/api/students?includeArchived=true"),
      api("/api/sessions"),
      api("/api/system/gateway-url").catch(() => ({ gateway_url: "" })),
    ]);
    setStatus(nextStatus);
    setStudents(nextStudents);
    setSessions(nextSessions);
    setGatewayUrl(gatewayRes.gateway_url || "");
  }

  async function openGatewaySetup() {
    try {
      const res = await api("/api/system/gateway-url");
      setGatewayUrl(res.gateway_url || "");
    } catch (err) {
      // ignore
    }
    setGatewayOpen(true);
  }

  async function saveGatewayUrl() {
    setSaving(true);
    try {
      await api("/api/system/gateway-url", {
        method: "POST",
        body: JSON.stringify({ gateway_url: gatewayUrl }),
      });
      setToast("SMS Gateway URL saved successfully.");
      setGatewayOpen(false);
      await refreshAll();
    } catch (err) {
      setToast(`Failed to save gateway URL: ${err.message}`);
    } finally {
      setSaving(false);
    }
  }



  useEffect(() => {
    refreshAll().catch((err) => setToast(err.message));
    loadModels();
  }, []);

  async function openSession(session) {
    setSelectedSession(session);
    setRecords(await api(`/api/sessions/${session.session_id}/attendance`));
  }

  async function exportMasterAttendanceSheet() {
    try {
      setToast("Compiling master attendance sheet...");
      const allAttendance = await api("/api/reports/attendance-sheet");
      
      if (!students.length) {
        setToast("No students to export.");
        return;
      }
      if (!sessions.length) {
        setToast("No sessions to export.");
        return;
      }

      // Sort sessions chronologically (oldest first)
      const sortedSessions = [...sessions].sort((a, b) => a.started_at.localeCompare(b.started_at));

      // Sort students strictly numerically by roll number
      const sortedStudents = [...students].sort((a, b) => {
        return (a.roll_number || "").localeCompare(b.roll_number || "", undefined, { numeric: true });
      });

      const baseHeaders = ["Student Name"];
      
      const sessionHeaders = [];
      const sessionIdToHeader = {};
      
      for (const session of sortedSessions) {
        const sId = session.session_id;
        const startedAt = session.started_at;
        const classSec = session.class_section;
        
        let dateStr = startedAt;
        try {
          const date = new Date(startedAt);
          const pad = (val) => String(val).padStart(2, "0");
          dateStr = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
        } catch (e) {
          // ignore
        }
        
        let header = `Date: ${dateStr}`;
        if (classSec) {
          header += ` (${classSec})`;
        }
        
        sessionHeaders.push(header);
        sessionIdToHeader[sId] = header;
      }

      const headers = [...baseHeaders, ...sessionHeaders];

      const rows = [];
      for (const student of sortedStudents) {
        const sId = student.student_id;
        const isArchived = !student.active || student.archived;
        
        let nameDisplay = student.full_name;
        if (student.roll_number) {
          nameDisplay += ` (${student.roll_number})`;
        }
        if (isArchived) {
          nameDisplay += " (Archived)";
        }

        const studentSessionVals = {};

        for (const session of sortedSessions) {
          const sIdSess = session.session_id;
          const header = sessionIdToHeader[sIdSess];
          const sessClass = session.class_section || "";
          const sessStatus = session.status || "";

          let isInRoster = false;
          if (!sessClass || sessClass === "All classes" || sessClass === student.class_section) {
            isInRoster = true;
          }

          // Enrollment date check
          const studentCreatedAt = student.created_at || "";
          const sessionStartedAt = session.started_at || "";
          if (studentCreatedAt && sessionStartedAt) {
            if (studentCreatedAt > sessionStartedAt) {
              isInRoster = false;
            }
          }

          let status = (allAttendance[sIdSess] || {})[sId] || "";
          if (status) {
            isInRoster = true;
          }

          if (status === "present") {
            studentSessionVals[header] = "pp";
          } else if (status === "absent") {
            studentSessionVals[header] = "Ab";
          } else {
            if (isInRoster) {
              if (sessStatus === "ended") {
                studentSessionVals[header] = "Ab";
              } else {
                studentSessionVals[header] = "";
              }
            } else {
              studentSessionVals[header] = "-";
            }
          }
        }

        const row = {
          "Student Name": nameDisplay,
          ...studentSessionVals,
        };
        rows.push(row);
      }

      downloadCsv(`attendance_sheet_${Date.now()}.csv`, rows);
      setToast("Master attendance sheet downloaded.");
    } catch (err) {
      setToast(`Export failed: ${err.message}`);
    }
  }

  async function resetDatabase() {
    if (
      !window.confirm(
        "Are you sure you want to permanently clear all attendance history? This will delete all recorded sessions, logs, and exported CSV sheets, but will KEEP all registered students and face profiles intact. This action cannot be undone!",
      )
    ) {
      return;
    }
    try {
      setToast("Resetting attendance logs...");
      await api("/api/system/reset", { method: "POST" });
      await refreshAll();
      setToast("Attendance logs reset successfully. Roster and students are intact!");
    } catch (err) {
      setToast(`Reset failed: ${err.message}`);
    }
  }

  const activeStudents = students.filter((student) => student.active && !student.archived);
  const archivedStudents = students.filter((student) => !student.active || student.archived);

  const navItems = [
    ["dashboard", BarChart3, "Dashboard"],
    ["students", Users, "Students"],
    ["live", Video, "Live Attendance"],
    ["reports", History, "Reports"],
  ];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="product-lockup">
          <div className="brand-mark small">
            <ShieldCheck size={22} />
          </div>
          <div>
            <strong>Attendance</strong>
            <span>Manager</span>
          </div>
        </div>
        <nav>
          {navItems.map(([key, Icon, label]) => (
            <button
              key={key}
              className={cls("nav-item", view === key && "active")}
              onClick={() => setView(key)}
            >
              <Icon size={18} />
              {label}
            </button>
          ))}
        </nav>
        <div className="sidebar-status">
          <span>{status?.backend || "loading"}</span>
          <strong>{status?.smsMode || "console"} SMS</strong>
        </div>
      </aside>

      <main className="workspace">
        <header className="topbar">
          <div>
            <h1>{navItems.find(([key]) => key === view)?.[2]}</h1>
            <p>{status?.status || "Starting services..."}</p>
          </div>
          <div className="top-actions">
            <button className="ghost-btn" onClick={openGatewaySetup}>
              <MessageSquare size={17} />
              Server-Send
            </button>
            {view === "reports" && (
              <button className="ghost-btn" onClick={exportMasterAttendanceSheet}>
                <Download size={17} />
                Export Attendance Sheet
              </button>
            )}
            <button className="ghost-btn" onClick={() => refreshAll().catch((err) => setToast(err.message))}>
              <RefreshCw size={17} />
              Refresh
            </button>
            <button
              className="ghost-btn danger"
              onClick={() => {
                localStorage.removeItem(AUTH_KEY);
                window.location.reload();
              }}
            >
              Logout
            </button>
          </div>
        </header>

        {toast && (
          <div className="toast" onClick={() => setToast("")}>
            {toast}
          </div>
        )}

        {modelError && <div className="alert">Face models failed to load: {modelError}</div>}
        {!modelsLoaded && !modelError && <div className="alert">Loading face recognition models...</div>}

        {view === "dashboard" && (
          <Dashboard
            status={status}
            activeStudents={activeStudents}
            archivedStudents={archivedStudents}
            sessions={sessions}
            onExport={() =>
              downloadCsv(
                `students_${Date.now()}.csv`,
                students.map((student) => ({
                  roll: student.roll_number,
                  name: student.full_name,
                  class: student.class_section,
                  parents: (student.parent_phones || []).join("; "),
                  active: student.active,
                  archived: student.archived,
                })),
              )
            }
            onExportMaster={exportMasterAttendanceSheet}
            onReset={resetDatabase}
            onOpenLive={() => setView("live")}
          />
        )}

        {view === "students" && (
          <StudentsView
            students={students}
            modelsLoaded={modelsLoaded}
            onChanged={async () => {
              await refreshAll();
              setToast("Student data updated.");
            }}
          />
        )}

        {view === "live" && (
          <LiveAttendance
            students={activeStudents}
            modelsLoaded={modelsLoaded}
            refreshAll={refreshAll}
            onToast={setToast}
          />
        )}

        {view === "reports" && (
          <Reports
            sessions={sessions}
            students={students}
            selectedSession={selectedSession}
            records={records}
            onOpenSession={openSession}
            onRefresh={refreshAll}
            onToast={setToast}
          />
        )}
      </main>

      {gatewayOpen && (
        <div className="modal-overlay" onClick={() => setGatewayOpen(false)}>
          <div className="modal-content" onClick={(event) => event.stopPropagation()}>
            <div className="modal-header">
              <h2>SMS Gateway Setup</h2>
              <button className="close-btn" onClick={() => setGatewayOpen(false)}>
                <XCircle size={22} />
              </button>
            </div>
            <div className="modal-body">
              <p className="modal-description">
                Configure your Android **SimpleSMS Gateway** app connection. 
                Ensure your phone and computer are connected to the <strong>same Wi-Fi network</strong>.
              </p>
              <label className="form-label">
                Gateway URL
                <input
                  type="url"
                  value={gatewayUrl}
                  onChange={(event) => setGatewayUrl(event.target.value)}
                  placeholder="e.g. http://192.168.1.5:8080/send"
                  className="modal-input"
                />
              </label>
            </div>
            <div className="modal-actions">
              <button className="ghost-btn" onClick={() => setGatewayOpen(false)}>
                Cancel
              </button>
              <button className="primary-btn" onClick={saveGatewayUrl} disabled={saving}>
                {saving ? <Loader2 className="spin" size={16} /> : <CheckCircle2 size={16} />}
                Start Server
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Dashboard({ status, activeStudents, archivedStudents, sessions, onExport, onExportMaster, onReset, onOpenLive }) {
  const running = sessions.filter((session) => session.status === "running").length;
  const latest = sessions[0];
  const trained = activeStudents.filter((student) => (student.face_descriptors || []).length > 0).length;

  return (
    <section className="dashboard-grid">
      <Metric label="Active students" value={activeStudents.length} tone="green" />
      <Metric label="Face profiles" value={`${trained}/${activeStudents.length}`} tone="blue" />
      <Metric label="Sessions" value={sessions.length} tone="ink" />
      <Metric label="Running" value={running} tone="amber" />

      <div className="panel span-2">
        <div className="panel-header">
          <div>
            <h2>System Health</h2>
            <p>{status?.firebaseDatabaseUrl || "Realtime Database not configured"}</p>
          </div>
          <Settings2 size={20} />
        </div>
        <div className="health-list">
          <div>
            <span>Storage</span>
            <strong>{status?.backend || "loading"}</strong>
          </div>
          <div>
            <span>SMS Mode</span>
            <strong>{status?.smsMode || "console"}</strong>
          </div>
          <div>
            <span>Archived Profiles</span>
            <strong>{archivedStudents.length}</strong>
          </div>
          <div>
            <span>Latest Session</span>
            <strong>{latest ? latest.session_id : "None"}</strong>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <div>
            <h2>Operations</h2>
            <p>Common daily actions</p>
          </div>
        </div>
        <div className="stack">
          <button className="primary-btn" onClick={onOpenLive}>
            <Video size={18} />
            Start Attendance
          </button>
          <button className="ghost-btn" onClick={onExport}>
            <Download size={18} />
            Export Students
          </button>
          <button className="ghost-btn" onClick={onExportMaster}>
            <Download size={18} />
            Export Attendance Sheet
          </button>
          <button className="ghost-btn danger" onClick={onReset}>
            <Trash2 size={18} />
            Reset Attendance
          </button>
        </div>
      </div>
    </section>
  );
}

function StudentsView({ students, modelsLoaded, onChanged }) {
  const [query, setQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [form, setForm] = useState(emptyStudentForm());
  const [sampleStatus, setSampleStatus] = useState("");
  const [cameraOpen, setCameraOpen] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [captureProgress, setCaptureProgress] = useState(0);
  const [faceGuide, setFaceGuide] = useState("Camera closed");
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const streamRef = useRef(null);
  const previewRef = useRef(null);
  const previewActiveRef = useRef(false);

  const selected = students.find((student) => student.student_id === selectedId);
  const filtered = students.filter((student) => {
    if (!showArchived && (!student.active || student.archived)) return false;
    const text = [
      student.roll_number,
      student.full_name,
      student.class_section,
      (student.parent_phones || []).join(" "),
    ].join(" ").toLowerCase();
    return text.includes(query.toLowerCase());
  });

  useEffect(() => {
    if (!selected) return;
    setForm({
      roll_number: selected.roll_number || "",
      full_name: selected.full_name || "",
      class_section: selected.class_section || "",
      parent_phones_text: (selected.parent_phones || []).join(", "),
      notes: selected.notes || "",
      face_descriptors: selected.face_descriptors || [],
      photo_data_url: selected.photo_data_url || "",
    });
    setSampleStatus(`${(selected.face_descriptors || []).length} saved face samples`);
  }, [selectedId]);

  async function startCamera() {
    if (!modelsLoaded) {
      setSampleStatus("Face models are still loading.");
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { width: 960, height: 720, facingMode: "user" },
      audio: false,
    });
    streamRef.current = stream;
    videoRef.current.srcObject = stream;
    await videoRef.current.play();
    setCameraOpen(true);
    setCaptureProgress(0);
    setFaceGuide("Looking for a face...");
    previewActiveRef.current = true;
    previewEnrollmentCamera();
  }

  function stopCamera() {
    previewActiveRef.current = false;
    if (previewRef.current) cancelAnimationFrame(previewRef.current);
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraOpen(false);
    setCapturing(false);
    setFaceGuide("Camera closed");
  }

  async function previewEnrollmentCamera() {
    if (!previewActiveRef.current || !videoRef.current || !streamRef.current) return;
    const detection = await faceapi.detectSingleFace(videoRef.current, detectorOptions());
    if (!previewActiveRef.current || !videoRef.current || !streamRef.current) return;
    drawFaceBox(detection, canvasRef.current, videoRef.current, "#14b8a6");
    setFaceGuide(detection ? "Face detected. Keep looking at the camera." : "No face found. Center your face.");
    previewRef.current = requestAnimationFrame(previewEnrollmentCamera);
  }

  async function captureSamples() {
    if (!videoRef.current) return;
    previewActiveRef.current = false;
    if (previewRef.current) cancelAnimationFrame(previewRef.current);
    setCapturing(true);
    setCaptureProgress(0);
    setFaceGuide("Capturing face samples...");
    const samples = [];
    let photo = "";
    for (let attempt = 0; attempt < 70 && samples.length < SAMPLE_TARGET; attempt += 1) {
      const detection = await faceapi
        .detectSingleFace(videoRef.current, detectorOptions())
        .withFaceLandmarks()
        .withFaceDescriptor();
      if (detection) {
        samples.push(toDescriptorArray(detection.descriptor));
        if (!photo) {
          photo = snapshotVideo(videoRef.current);
        }
      }
      setSampleStatus(`Captured ${samples.length}/${SAMPLE_TARGET} face samples`);
      setCaptureProgress(Math.round((samples.length / SAMPLE_TARGET) * 100));
      await new Promise((resolve) => setTimeout(resolve, 80));
    }
    setCapturing(false);
    if (samples.length < 4) {
      setSampleStatus("Could not capture enough face samples. Improve light and face the camera.");
      setFaceGuide("Capture failed. Keep your face centered and try again.");
      previewActiveRef.current = true;
      previewEnrollmentCamera();
      return;
    }
    setForm((current) => ({
      ...current,
      face_descriptors: samples,
      photo_data_url: photo,
    }));
    setSampleStatus(`${samples.length} face samples ready`);
    setFaceGuide("Face profile captured.");
    stopCamera();
  }

  async function saveStudent(event) {
    event.preventDefault();
    const payload = {
      roll_number: form.roll_number.trim(),
      full_name: form.full_name.trim(),
      class_section: form.class_section.trim(),
      parent_phones: form.parent_phones_text
        .split(/[;,]/)
        .map((phone) => phone.trim())
        .filter(Boolean),
      notes: form.notes.trim(),
      face_descriptors: form.face_descriptors,
      photo_data_url: form.photo_data_url,
    };
    if (!payload.roll_number || !payload.full_name) {
      setSampleStatus("Roll number and student name are required.");
      return;
    }
    if (!payload.face_descriptors.length) {
      setSampleStatus("Capture face samples before saving.");
      return;
    }
    await api("/api/students", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    setSelectedId("");
    setForm(emptyStudentForm());
    setSampleStatus("Profile saved.");
    await onChanged();
  }

  async function archiveSelected(archived) {
    if (!selected) return;
    await api(`/api/students/${selected.student_id}/archive`, {
      method: "PATCH",
      body: JSON.stringify({ archived }),
    });
    await onChanged();
  }

  async function deleteSelected() {
    if (!selected) return;
    if (!window.confirm(`Permanently delete ${selected.full_name}? Archive is safer.`)) return;
    await api(`/api/students/${selected.student_id}`, { method: "DELETE" });
    setSelectedId("");
    setForm(emptyStudentForm());
    await onChanged();
  }

  return (
    <section className="two-column">
      <div className="panel form-panel">
        <div className="panel-header">
          <div>
            <h2>{selected ? "Edit Student" : "New Student"}</h2>
            <p>{sampleStatus || "Create a reliable face profile before saving."}</p>
          </div>
          <UserRound size={20} />
        </div>
        <form className="student-form" onSubmit={saveStudent}>
          <label>
            Roll number
            <input
              value={form.roll_number}
              disabled={Boolean(selected)}
              onChange={(event) => setForm({ ...form, roll_number: event.target.value })}
            />
          </label>
          <label>
            Student name
            <input value={form.full_name} onChange={(event) => setForm({ ...form, full_name: event.target.value })} />
          </label>
          <label>
            Class / section
            <input value={form.class_section} onChange={(event) => setForm({ ...form, class_section: event.target.value })} />
          </label>
          <label>
            Parent numbers
            <input value={form.parent_phones_text} onChange={(event) => setForm({ ...form, parent_phones_text: event.target.value })} />
          </label>
          <label>
            Notes
            <textarea value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} />
          </label>

          <div className="face-preview">
            {form.photo_data_url ? <img src={form.photo_data_url} alt="" /> : <Camera size={34} />}
            <span>{form.face_descriptors.length} embedding samples</span>
          </div>

          <div className="button-row">
            <button type="button" className="ghost-btn" onClick={cameraOpen ? stopCamera : startCamera}>
              <Camera size={17} />
              {cameraOpen ? "Close Camera" : "Open Camera"}
            </button>
            <button type="submit" className="primary-btn">
              <CheckCircle2 size={17} />
              Save
            </button>
          </div>

          {selected && (
            <div className="button-row">
              <button type="button" className="ghost-btn" onClick={() => archiveSelected(!selected.archived)}>
                {selected.archived ? <RotateCcw size={17} /> : <Archive size={17} />}
                {selected.archived ? "Restore" : "Archive"}
              </button>
              <button type="button" className="ghost-btn danger" onClick={deleteSelected}>
                <Trash2 size={17} />
                Delete
              </button>
            </div>
          )}

          <button
            type="button"
            className="text-btn"
            onClick={() => {
              setSelectedId("");
              setForm(emptyStudentForm());
              setSampleStatus("");
            }}
          >
            Clear form
          </button>
        </form>

        <div className={cls("camera-drawer", cameraOpen && "open")}>
          <div className="enroll-stage">
            <video ref={videoRef} muted playsInline />
            <canvas ref={canvasRef} />
            <div className="capture-hud">
              <strong>{faceGuide}</strong>
              <div className="progress-track">
                <span style={{ width: `${captureProgress}%` }} />
              </div>
            </div>
          </div>
          <button className="primary-btn" onClick={captureSamples} disabled={capturing}>
            {capturing ? <Loader2 className="spin" size={18} /> : <Camera size={18} />}
            Capture Samples
          </button>
        </div>
      </div>

      <div className="panel">
        <div className="list-toolbar">
          <div className="searchbox">
            <Search size={17} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search students" />
          </div>
          <label className="checkline">
            <input type="checkbox" checked={showArchived} onChange={(event) => setShowArchived(event.target.checked)} />
            Archived
          </label>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Roll</th>
                <th>Name</th>
                <th>Class</th>
                <th>Parents</th>
                <th>Face</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((student) => (
                <tr
                  key={student.student_id}
                  className={cls(selectedId === student.student_id && "selected")}
                  onClick={() => setSelectedId(student.student_id)}
                >
                  <td>{student.roll_number}</td>
                  <td>{student.full_name}</td>
                  <td>{student.class_section || "-"}</td>
                  <td>{(student.parent_phones || []).join(", ") || "-"}</td>
                  <td>{(student.face_descriptors || []).length}</td>
                  <td>
                    <span className={cls("pill", student.archived ? "muted" : "good")}>
                      {student.archived ? "Archived" : "Active"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function emptyStudentForm() {
  return {
    roll_number: "",
    full_name: "",
    class_section: "",
    parent_phones_text: "",
    notes: "",
    face_descriptors: [],
    photo_data_url: "",
  };
}

function snapshotVideo(video) {
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth || 640;
  canvas.height = video.videoHeight || 480;
  const context = canvas.getContext("2d");
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.8);
}

function drawFaceBox(result, canvas, video, color = "#22c55e") {
  if (!canvas || !video) return;
  canvas.width = video.videoWidth || 960;
  canvas.height = video.videoHeight || 720;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  if (!result) return;
  const box = result.detection?.box || result.box;
  if (!box) return;
  context.strokeStyle = color;
  context.lineWidth = 4;
  context.strokeRect(box.x, box.y, box.width, box.height);
}

function LiveAttendance({ students, modelsLoaded, refreshAll, onToast }) {
  const [classFilter, setClassFilter] = useState("All classes");
  const [threshold, setThreshold] = useState(DEFAULT_THRESHOLD);
  const [stableFrames, setStableFrames] = useState(DEFAULT_STABLE_FRAMES);
  const [session, setSession] = useState(null);
  const [records, setRecords] = useState({});
  const [messageLog, setMessageLog] = useState([]);
  const [cameraState, setCameraState] = useState("idle");
  const [matchLabel, setMatchLabel] = useState("Camera idle");
  const [sendSms, setSendSms] = useState(true);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const streamRef = useRef(null);
  const rafRef = useRef(null);
  const candidateRef = useRef({ id: "", frames: 0 });
  const sessionRef = useRef(null);
  const recordsRef = useRef({});
  const rosterRef = useRef([]);
  const thresholdRef = useRef(DEFAULT_THRESHOLD);
  const stableFramesRef = useRef(DEFAULT_STABLE_FRAMES);

  const classes = useMemo(
    () => ["All classes", ...Array.from(new Set(students.map((student) => student.class_section).filter(Boolean))).sort()],
    [students],
  );

  const roster = useMemo(
    () =>
      students.filter(
        (student) =>
          (classFilter === "All classes" || student.class_section === classFilter) &&
          (student.face_descriptors || []).length > 0,
      ),
    [students, classFilter],
  );

  const presentCount = Object.values(records).filter((record) => record.status === "present").length;
  const absentCount = Object.values(records).filter((record) => record.status === "absent").length;

  useEffect(() => {
    rosterRef.current = roster;
  }, [roster]);

  useEffect(() => {
    thresholdRef.current = threshold;
  }, [threshold]);

  useEffect(() => {
    stableFramesRef.current = stableFrames;
  }, [stableFrames]);

  async function startSession() {
    if (!modelsLoaded) {
      onToast("Face models are still loading.");
      return;
    }
    if (!roster.length) {
      onToast("No trained students in this class. Capture face samples first.");
      return;
    }
    const newSession = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({
        class_section: classFilter === "All classes" ? "" : classFilter,
        roster_ids: roster.map((student) => student.student_id),
        roster_count: roster.length,
      }),
    });
    sessionRef.current = newSession;
    recordsRef.current = {};
    setSession(newSession);
    setRecords({});
    setMessageLog([`Started session ${newSession.session_id}`]);
    await startCameraLoop();
  }

  async function startCameraLoop() {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { width: 960, height: 720, facingMode: "user" },
      audio: false,
    });
    streamRef.current = stream;
    videoRef.current.srcObject = stream;
    await videoRef.current.play();
    setCameraState("running");
    recognizeLoop();
  }

  function stopCameraLoop() {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraState("idle");
  }

  async function recognizeLoop() {
    if (!videoRef.current || !streamRef.current) return;
    const result = await faceapi
      .detectSingleFace(videoRef.current, detectorOptions())
      .withFaceLandmarks()
      .withFaceDescriptor();

    drawDetection(result);

    if (!result) {
      candidateRef.current = { id: "", frames: 0 };
      setMatchLabel("No face detected");
    } else {
      const match = bestMatchForDescriptor(
        Array.from(result.descriptor),
        rosterRef.current,
        thresholdRef.current,
      );
      if (!match.student) {
        candidateRef.current = { id: "", frames: 0 };
        setMatchLabel(
          match.ambiguous
            ? `Checking face, not confident yet (${match.score.toFixed(2)})`
            : match.score
              ? `Unknown (${match.score.toFixed(2)})`
              : "Unknown",
        );
      } else {
        const current = candidateRef.current;
        if (current.id === match.student.student_id) {
          current.frames += 1;
        } else {
          candidateRef.current = { id: match.student.student_id, frames: 1 };
        }
        setMatchLabel(
          `${match.student.roll_number} ${match.student.full_name} ${candidateRef.current.frames}/${stableFramesRef.current} (${match.score.toFixed(2)})`,
        );
        if (candidateRef.current.frames >= stableFramesRef.current) {
          markStudent(match.student, "present", "face");
          candidateRef.current = { id: "", frames: 0 };
        }
      }
    }

    rafRef.current = requestAnimationFrame(recognizeLoop);
  }

  function drawDetection(result) {
    drawFaceBox(result, canvasRef.current, videoRef.current, "#22c55e");
  }

  async function markStudent(student, status, method) {
    const activeSession = sessionRef.current;
    if (!activeSession) return;
    const existing = recordsRef.current[student.student_id];
    if (existing?.status === status && status === "present") return;
    const record = {
      student_id: student.student_id,
      roll_number: student.roll_number,
      full_name: student.full_name,
      class_section: student.class_section,
      status,
      method,
      marked_at: new Date().toISOString(),
    };
    recordsRef.current = { ...recordsRef.current, [student.student_id]: record };
    setRecords(recordsRef.current);
    setMessageLog((current) => [
      ...current,
      `${status === "present" ? "Present" : "Absent"}: ${student.roll_number} ${student.full_name}`,
    ]);
    try {
      const saved = await api(`/api/sessions/${activeSession.session_id}/attendance`, {
        method: "POST",
        body: JSON.stringify(record),
      });
      recordsRef.current = { ...recordsRef.current, [student.student_id]: saved };
      setRecords(recordsRef.current);
    } catch (err) {
      onToast(`Could not save attendance: ${err.message}`);
    }
  }

  async function endSession() {
    const activeSession = sessionRef.current;
    if (!activeSession) return;
    stopCameraLoop();
    const finalRecords = { ...recordsRef.current };
    const absentees = [];
    for (const student of rosterRef.current) {
      if (finalRecords[student.student_id]?.status !== "present") {
        const saved = await api(`/api/sessions/${activeSession.session_id}/attendance`, {
          method: "POST",
          body: JSON.stringify({
            student_id: student.student_id,
            roll_number: student.roll_number,
            full_name: student.full_name,
            class_section: student.class_section,
            status: "absent",
            method: "session_end",
          }),
        });
        finalRecords[student.student_id] = saved;
        absentees.push(student);
      }
    }
    recordsRef.current = finalRecords;
    setRecords(finalRecords);
    await api(`/api/sessions/${activeSession.session_id}/end`, {
      method: "PATCH",
      body: JSON.stringify({
        present_count: rosterRef.current.length - absentees.length,
        absent_count: absentees.length,
      }),
    });
    if (sendSms) {
      await sendAbsentSms(absentees, activeSession.session_id);
    }
    setMessageLog((current) => [
      ...current,
      `Ended session: ${rosterRef.current.length - absentees.length} present, ${absentees.length} absent`,
    ]);
    sessionRef.current = null;
    setSession(null);
    await refreshAll();
  }

  async function sendAbsentSms(absentees, sessionId) {
    const { dateStr, timeStr } = formatSessionDateTime(new Date().toISOString());
    for (const student of absentees) {
      const classInfo = student.class_section ? `, Class: ${student.class_section}` : "";
      const message =
        `Dear Parent/Guardian,\n\n` +
        `This is to inform you that your son/daughter ${student.full_name} (Roll No: ${student.roll_number}${classInfo}) was marked ABSENT.\n\n` +
        `📅 Date: ${dateStr}\n` +
        `⏰ Time: ${timeStr}\n\n` +
        `Regards,\nTerna College of Engineering, Dharashiv`;
      for (const phone of student.parent_phones || []) {
        const result = await api("/api/sms", {
          method: "POST",
          body: JSON.stringify({ student, phone, message, session_id: sessionId }),
        });
        setMessageLog((current) => [...current, `${student.roll_number} to ${phone}: ${result.detail}`]);
      }
    }
  }

  useEffect(() => () => stopCameraLoop(), []);

  return (
    <section className="live-grid">
      <div className="panel camera-panel">
        <div className="panel-header">
          <div>
            <h2>Recognition Camera</h2>
            <p>{matchLabel}</p>
          </div>
          <Video size={20} />
        </div>
        <div className="video-stage">
          <video ref={videoRef} muted playsInline />
          <canvas ref={canvasRef} />
          {cameraState === "idle" && <div className="video-placeholder">Camera not running</div>}
        </div>
        <div className="session-controls">
          <select value={classFilter} onChange={(event) => setClassFilter(event.target.value)} disabled={Boolean(session)}>
            {classes.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
          <label className="checkline">
            <input type="checkbox" checked={sendSms} onChange={(event) => setSendSms(event.target.checked)} />
            SMS absentees
          </label>
          <button type="button" className="ghost-btn" onClick={() => setAdvancedOpen((value) => !value)}>
            <Settings2 size={17} />
            Advanced
          </button>
        </div>
        {advancedOpen && (
          <div className="advanced-panel">
            <label>
              Recognition tolerance
              <input
                type="range"
                min="0.50"
                max="0.78"
                step="0.01"
                value={threshold}
                onChange={(event) => setThreshold(Number(event.target.value))}
              />
              <span>{threshold.toFixed(2)}</span>
            </label>
            <label>
              Confirm frames
              <input
                type="number"
                min="1"
                max="8"
                value={stableFrames}
                onChange={(event) => setStableFrames(Number(event.target.value))}
              />
            </label>
          </div>
        )}
        <div className="button-row">
          <button className="primary-btn" onClick={startSession} disabled={Boolean(session)}>
            <Video size={18} />
            Start Session
          </button>
          <button className="ghost-btn danger" onClick={endSession} disabled={!session}>
            <XCircle size={18} />
            End Session
          </button>
        </div>
      </div>

      <div className="panel roster-panel">
        <div className="panel-header">
          <div>
            <h2>Attendance Status</h2>
            <p>
              {presentCount} present, {absentCount} absent, {roster.length} trained
            </p>
          </div>
          <Users size={20} />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Roll</th>
                <th>Name</th>
                <th>Status</th>
                <th>Manual</th>
              </tr>
            </thead>
            <tbody>
              {roster.map((student) => {
                const record = records[student.student_id];
                return (
                  <tr key={student.student_id}>
                    <td>{student.roll_number}</td>
                    <td>{student.full_name}</td>
                    <td>
                      <span className={cls("pill", record?.status === "present" ? "good" : record?.status === "absent" ? "bad" : "muted")}>
                        {record?.status || "waiting"}
                      </span>
                    </td>
                    <td>
                      <button className="icon-btn" onClick={() => markStudent(student, "present", "manual")} disabled={!session}>
                        <CheckCircle2 size={16} />
                      </button>
                      <button className="icon-btn" onClick={() => markStudent(student, "absent", "manual")} disabled={!session}>
                        <XCircle size={16} />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function Reports({ sessions, students, selectedSession, records, onOpenSession, onRefresh, onToast }) {
  async function resendSms() {
    if (!selectedSession) return;
    const { dateStr, timeStr } = formatSessionDateTime(selectedSession.started_at);
    const absentees = records
      .filter((record) => record.status === "absent")
      .map((record) => students.find((student) => student.student_id === record.student_id))
      .filter(Boolean);
    for (const student of absentees) {
      const classInfo = student.class_section ? `, Class: ${student.class_section}` : "";
      const message =
        `Dear Parent/Guardian,\n\n` +
        `This is to inform you that your son/daughter ${student.full_name} (Roll No: ${student.roll_number}${classInfo}) was marked ABSENT.\n\n` +
        `📅 Date: ${dateStr}\n` +
        `⏰ Time: ${timeStr}\n\n` +
        `Regards,\nTerna College of Engineering, Dharashiv`;
      for (const phone of student.parent_phones || []) {
        await api("/api/sms", {
          method: "POST",
          body: JSON.stringify({ student, phone, message, session_id: selectedSession.session_id }),
        });
      }
    }
    onToast(`Sent SMS workflow for ${absentees.length} absentees.`);
  }

  return (
    <section className="reports-grid">
      <div className="panel">
        <div className="panel-header">
          <div>
            <h2>Sessions</h2>
            <p>{sessions.length} recorded sessions</p>
          </div>
          <History size={20} />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Session</th>
                <th>Class</th>
                <th>Status</th>
                <th>Present</th>
                <th>Absent</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((session) => (
                <tr
                  key={session.session_id}
                  className={cls(selectedSession?.session_id === session.session_id && "selected")}
                  onClick={() => onOpenSession(session)}
                >
                  <td>{session.session_id}</td>
                  <td>{session.class_section || "All"}</td>
                  <td>{session.status}</td>
                  <td>{session.present_count || 0}</td>
                  <td>{session.absent_count || 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="panel">
        <div className="panel-header">
          <div>
            <h2>Attendance Records</h2>
            <p>{selectedSession ? selectedSession.session_id : "Select a session"}</p>
          </div>
          <div className="compact-actions">
            <button
              className="icon-btn"
              onClick={() =>
                downloadCsv(
                  `session_${selectedSession?.session_id || Date.now()}.csv`,
                  records.map((record) => ({
                    status: record.status,
                    roll: record.roll_number,
                    name: record.full_name,
                    class: record.class_section,
                    method: record.method,
                    time: record.marked_at,
                  })),
                )
              }
              disabled={!selectedSession}
            >
              <Download size={16} />
            </button>
            <button className="icon-btn" onClick={resendSms} disabled={!selectedSession}>
              <Send size={16} />
            </button>
            <button className="icon-btn" onClick={onRefresh}>
              <RefreshCw size={16} />
            </button>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Status</th>
                <th>Roll</th>
                <th>Name</th>
                <th>Class</th>
                <th>Method</th>
              </tr>
            </thead>
            <tbody>
              {records.map((record) => (
                <tr key={`${record.student_id}-${record.status}`}>
                  <td>
                    <span className={cls("pill", record.status === "present" ? "good" : "bad")}>{record.status}</span>
                  </td>
                  <td>{record.roll_number}</td>
                  <td>{record.full_name}</td>
                  <td>{record.class_section}</td>
                  <td>{record.method}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function Root() {
  const [loggedIn, setLoggedIn] = useState(localStorage.getItem(AUTH_KEY) === "true");
  return loggedIn ? <AppShell /> : <Login onLogin={() => setLoggedIn(true)} />;
}

createRoot(document.getElementById("root")).render(<Root />);
