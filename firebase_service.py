import base64
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import firebase_admin
from firebase_admin import credentials, firestore
from firebase_admin import db as realtime_db

from config import FIREBASE_DATABASE_URL, FIREBASE_SERVICE_ACCOUNT, LOCAL_DB_PATH


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def student_id_from_roll(roll_number: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", roll_number.strip())
    return cleaned.strip("_").lower()


class FirebaseService:
    def __init__(self) -> None:
        self.db = None
        self.backend = "local"
        self.status_message = "Local demo mode"
        self._local_path = LOCAL_DB_PATH
        self._local_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_firebase()

    @property
    def online(self) -> bool:
        return self.db is not None

    def _init_firebase(self) -> None:
        if not FIREBASE_SERVICE_ACCOUNT:
            self.status_message = (
                "Firebase not configured. Using local demo data until .env is set."
            )
            return

        service_account = Path(FIREBASE_SERVICE_ACCOUNT)
        if not service_account.exists():
            self.status_message = f"Firebase JSON not found: {service_account}"
            return

        try:
            if not firebase_admin._apps:
                cred = credentials.Certificate(str(service_account))
                options = {}
                if FIREBASE_DATABASE_URL:
                    options["databaseURL"] = FIREBASE_DATABASE_URL
                firebase_admin.initialize_app(cred, options)

            if FIREBASE_DATABASE_URL:
                self.db = realtime_db.reference("/")
                self.backend = "realtime"
                self.status_message = "Connected to Firebase Realtime Database"
            else:
                self.db = firestore.client()
                self.backend = "firestore"
                self.status_message = "Connected to Firebase Firestore"
        except Exception as exc:
            self.db = None
            self.backend = "local"
            self.status_message = f"Firebase failed, using local demo data: {exc}"

    def _load_local(self) -> Dict[str, Any]:
        if not self._local_path.exists():
            return {"students": {}, "sessions": {}, "messages": []}
        try:
            with self._local_path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (json.JSONDecodeError, OSError):
            return {"students": {}, "sessions": {}, "messages": []}

    def _save_local(self, data: Dict[str, Any]) -> None:
        with self._local_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)

    def _normalize_student(self, student: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(student)
        normalized.setdefault("active", True)
        normalized.setdefault("archived", False)
        normalized.setdefault("parent_phones", [])
        normalized.setdefault("class_section", "")
        normalized.setdefault("notes", "")
        return normalized

    def list_students(self, include_archived: bool = False) -> List[Dict[str, Any]]:
        if self.backend == "realtime":
            students_map = self.db.child("students").get() or {}
            students = [self._normalize_student(student) for student in students_map.values()]
            if not include_archived:
                students = [
                    student
                    for student in students
                    if student.get("active", True) and not student.get("archived", False)
                ]
            return sorted(students, key=lambda item: item.get("roll_number", ""))

        if self.backend == "firestore":
            docs = (
                self.db.collection("students")
                .order_by("roll_number")
                .stream()
            )
            students = [self._normalize_student(doc.to_dict()) for doc in docs]
            if not include_archived:
                students = [
                    student
                    for student in students
                    if student.get("active", True) and not student.get("archived", False)
                ]
            return students

        data = self._load_local()
        students = [
            self._normalize_student(student)
            for student in data.get("students", {}).values()
        ]
        if not include_archived:
            students = [
                student
                for student in students
                if student.get("active", True) and not student.get("archived", False)
            ]
        return sorted(students, key=lambda item: item.get("roll_number", ""))

    def get_student(self, student_id: str) -> Optional[Dict[str, Any]]:
        if self.backend == "realtime":
            student = self.db.child("students").child(student_id).get()
            return self._normalize_student(student) if student else None

        if self.backend == "firestore":
            doc = self.db.collection("students").document(student_id).get()
            return self._normalize_student(doc.to_dict()) if doc.exists else None

        student = self._load_local().get("students", {}).get(student_id)
        return self._normalize_student(student) if student else None

    def upsert_student(
        self,
        *,
        roll_number: str,
        full_name: str,
        class_section: str,
        parent_phones: List[str],
        notes: str,
        photo_bytes: Optional[bytes],
        face_sample_bytes: Optional[List[bytes]] = None,
    ) -> Dict[str, Any]:
        student_id = student_id_from_roll(roll_number)
        existing = self.get_student(student_id) or {}
        created_at = existing.get("created_at", now_iso())

        student = {
            "student_id": student_id,
            "roll_number": roll_number.strip(),
            "full_name": full_name.strip(),
            "class_section": class_section.strip(),
            "parent_phones": parent_phones,
            "notes": notes.strip(),
            "active": existing.get("active", True),
            "archived": existing.get("archived", False),
            "created_at": created_at,
            "updated_at": now_iso(),
        }
        if photo_bytes is not None:
            student["photo_base64"] = base64.b64encode(photo_bytes).decode("ascii")
        elif existing.get("photo_base64"):
            student["photo_base64"] = existing["photo_base64"]

        if face_sample_bytes:
            student["face_samples_base64"] = [
                base64.b64encode(sample).decode("ascii")
                for sample in face_sample_bytes
            ]
        elif existing.get("face_samples_base64"):
            student["face_samples_base64"] = existing["face_samples_base64"]

        if self.backend == "realtime":
            self.db.child("students").child(student_id).set(student)
        elif self.backend == "firestore":
            self.db.collection("students").document(student_id).set(student, merge=True)
        else:
            data = self._load_local()
            data.setdefault("students", {})[student_id] = student
            self._save_local(data)

        return student

    def set_student_archived(self, student_id: str, archived: bool) -> None:
        payload = {
            "active": not archived,
            "archived": archived,
            "archived_at": now_iso() if archived else None,
            "updated_at": now_iso(),
        }

        if self.backend == "realtime":
            self.db.child("students").child(student_id).update(payload)
        elif self.backend == "firestore":
            self.db.collection("students").document(student_id).set(payload, merge=True)
        else:
            data = self._load_local()
            student = data.setdefault("students", {}).setdefault(student_id, {})
            student.update(payload)
            self._save_local(data)

    def delete_student(self, student_id: str) -> None:
        if self.backend == "realtime":
            self.db.child("students").child(student_id).delete()
        elif self.backend == "firestore":
            self.db.collection("students").document(student_id).delete()
        else:
            data = self._load_local()
            data.setdefault("students", {}).pop(student_id, None)
            self._save_local(data)

    def list_class_sections(self) -> List[str]:
        sections = {
            student.get("class_section", "").strip()
            for student in self.list_students()
            if student.get("class_section", "").strip()
        }
        return sorted(sections)

    def create_session(self, class_section: str = "", roster_count: int = 0) -> str:
        session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        session = {
            "session_id": session_id,
            "started_at": now_iso(),
            "status": "running",
            "class_section": class_section,
            "roster_count": roster_count,
            "present_count": 0,
            "absent_count": 0,
        }

        if self.backend == "realtime":
            self.db.child("sessions").child(session_id).set(
                {
                    **session,
                    "attendance": {},
                }
            )
        elif self.backend == "firestore":
            self.db.collection("sessions").document(session_id).set(session)
        else:
            data = self._load_local()
            data.setdefault("sessions", {})[session_id] = {
                **session,
                "attendance": {},
            }
            self._save_local(data)

        return session_id

    def list_sessions(self, limit: int = 100) -> List[Dict[str, Any]]:
        if self.backend == "realtime":
            sessions_map = self.db.child("sessions").get() or {}
            sessions = []
            for session_id, session in sessions_map.items():
                if isinstance(session, dict):
                    sessions.append({"session_id": session_id, **session})
            return sorted(
                sessions,
                key=lambda item: item.get("started_at", ""),
                reverse=True,
            )[:limit]

        if self.backend == "firestore":
            docs = (
                self.db.collection("sessions")
                .order_by("started_at", direction=firestore.Query.DESCENDING)
                .limit(limit)
                .stream()
            )
            return [doc.to_dict() for doc in docs]

        data = self._load_local()
        sessions = []
        for session_id, session in data.get("sessions", {}).items():
            if isinstance(session, dict):
                sessions.append({"session_id": session_id, **session})
        return sorted(
            sessions,
            key=lambda item: item.get("started_at", ""),
            reverse=True,
        )[:limit]

    def get_session_attendance(self, session_id: str) -> List[Dict[str, Any]]:
        if self.backend == "realtime":
            attendance = (
                self.db.child("sessions")
                .child(session_id)
                .child("attendance")
                .get()
                or {}
            )
            return sorted(
                attendance.values(),
                key=lambda item: (item.get("status", ""), item.get("roll_number", "")),
            )

        if self.backend == "firestore":
            docs = (
                self.db.collection("sessions")
                .document(session_id)
                .collection("attendance")
                .stream()
            )
            return sorted(
                [doc.to_dict() for doc in docs],
                key=lambda item: (item.get("status", ""), item.get("roll_number", "")),
            )

        data = self._load_local()
        attendance = (
            data.get("sessions", {})
            .get(session_id, {})
            .get("attendance", {})
        )
        return sorted(
            attendance.values(),
            key=lambda item: (item.get("status", ""), item.get("roll_number", "")),
        )

    def mark_attendance(
        self,
        session_id: str,
        student: Dict[str, Any],
        status: str,
        method: str,
    ) -> None:
        record = {
            "student_id": student["student_id"],
            "roll_number": student["roll_number"],
            "full_name": student["full_name"],
            "class_section": student.get("class_section", ""),
            "status": status,
            "method": method,
            "marked_at": now_iso(),
        }

        if self.backend == "realtime":
            (
                self.db.child("sessions")
                .child(session_id)
                .child("attendance")
                .child(student["student_id"])
                .set(record)
            )
        elif self.backend == "firestore":
            (
                self.db.collection("sessions")
                .document(session_id)
                .collection("attendance")
                .document(student["student_id"])
                .set(record, merge=True)
            )
        else:
            data = self._load_local()
            session = data.setdefault("sessions", {}).setdefault(
                session_id, {"attendance": {}}
            )
            session.setdefault("attendance", {})[student["student_id"]] = record
            self._save_local(data)

    def end_session(
        self,
        session_id: str,
        present_count: int,
        absent_count: int,
    ) -> None:
        payload = {
            "status": "ended",
            "ended_at": now_iso(),
            "present_count": present_count,
            "absent_count": absent_count,
        }

        if self.backend == "realtime":
            self.db.child("sessions").child(session_id).update(payload)
        elif self.backend == "firestore":
            self.db.collection("sessions").document(session_id).set(payload, merge=True)
        else:
            data = self._load_local()
            data.setdefault("sessions", {}).setdefault(session_id, {}).update(payload)
            self._save_local(data)

    def save_message_log(
        self,
        *,
        session_id: str,
        student: Dict[str, Any],
        phone: str,
        message: str,
        provider: str,
        success: bool,
        detail: str,
    ) -> None:
        record = {
            "session_id": session_id,
            "student_id": student["student_id"],
            "roll_number": student["roll_number"],
            "full_name": student["full_name"],
            "phone": phone,
            "message": message,
            "provider": provider,
            "success": success,
            "detail": detail,
            "created_at": now_iso(),
        }

        if self.backend == "realtime":
            self.db.child("message_logs").push(record)
        elif self.backend == "firestore":
            self.db.collection("message_logs").add(record)
        else:
            data = self._load_local()
            data.setdefault("messages", []).append(record)
            self._save_local(data)

    def dashboard_summary(self) -> Dict[str, Any]:
        students = self.list_students(include_archived=True)
        sessions = self.list_sessions(limit=200)
        active_students = [
            student
            for student in students
            if student.get("active", True) and not student.get("archived", False)
        ]
        archived_students = [
            student
            for student in students
            if not student.get("active", True) or student.get("archived", False)
        ]
        ended_sessions = [
            session
            for session in sessions
            if session.get("status") == "ended"
        ]
        running_sessions = [
            session
            for session in sessions
            if session.get("status") == "running"
        ]
        latest_session = sessions[0] if sessions else None

        return {
            "active_students": len(active_students),
            "archived_students": len(archived_students),
            "total_sessions": len(sessions),
            "ended_sessions": len(ended_sessions),
            "running_sessions": len(running_sessions),
            "latest_session": latest_session,
            "backend": self.backend,
            "status_message": self.status_message,
        }

    def get_all_attendance_data(self) -> Dict[str, Dict[str, str]]:
        """
        Retrieves all attendance records across all sessions.
        Returns a nested dictionary mapping session_id -> student_id -> status ("present" or "absent").
        Optimized per storage backend.
        """
        if self.backend == "realtime":
            sessions_map = self.db.child("sessions").get() or {}
            result = {}
            for session_id, session in sessions_map.items():
                if not isinstance(session, dict):
                    continue
                result[session_id] = {}
                attendance = session.get("attendance", {})
                for student_id, record in attendance.items():
                    if isinstance(record, dict):
                        result[session_id][student_id] = record.get("status", "")
            return result

        if self.backend == "firestore":
            try:
                docs = self.db.collection_group("attendance").stream()
                result = {}
                for doc in docs:
                    record = doc.to_dict()
                    session_id = doc.reference.parent.parent.id
                    student_id = record.get("student_id") or doc.id
                    if session_id not in result:
                        result[session_id] = {}
                    result[session_id][student_id] = record.get("status", "")
                return result
            except Exception:
                # Fallback: query each session individually
                sessions = self.list_sessions()
                result = {}
                for s in sessions:
                    s_id = s["session_id"]
                    result[s_id] = {}
                    records = self.get_session_attendance(s_id)
                    for r in records:
                        result[s_id][r["student_id"]] = r.get("status", "")
                return result

        # Local backend
        data = self._load_local()
        result = {}
        for session_id, session in data.get("sessions", {}).items():
            result[session_id] = {}
            attendance = session.get("attendance", {})
            for student_id, record in attendance.items():
                result[session_id][student_id] = record.get("status", "")
        return result

