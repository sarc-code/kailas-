import csv
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from config import (
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    CAMERA_INDEX,
    DATA_DIR,
    RECOGNITION_STABLE_FRAMES,
)
from face_service import FaceService, RecognitionResult, capture_profile_samples
from firebase_service import FirebaseService
from sms_service import create_sms_provider


EXPORT_DIR = DATA_DIR / "exports"


class LoginScreen:
    def __init__(self, root: tk.Tk, on_success) -> None:
        self.root = root
        self.on_success = on_success
        self.root.title("Attendance Manager Login")
        self.root.geometry("430x280")
        self.root.minsize(430, 280)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.username_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.error_var = tk.StringVar()

        self.frame = ttk.Frame(root, padding=30)
        self.frame.grid(row=0, column=0, sticky="nsew")
        self.frame.columnconfigure(0, weight=1)

        ttk.Label(
            self.frame,
            text="Attendance Manager",
            font=("Segoe UI", 18, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            self.frame,
            text="Secure operator login",
        ).grid(row=1, column=0, sticky="w", pady=(0, 18))

        ttk.Label(self.frame, text="Username").grid(row=2, column=0, sticky="w")
        self.username_entry = ttk.Entry(self.frame, textvariable=self.username_var)
        self.username_entry.grid(row=3, column=0, sticky="ew", pady=(2, 12))

        ttk.Label(self.frame, text="Password").grid(row=4, column=0, sticky="w")
        self.password_entry = ttk.Entry(
            self.frame,
            textvariable=self.password_var,
            show="*",
        )
        self.password_entry.grid(row=5, column=0, sticky="ew", pady=(2, 14))
        self.password_entry.bind("<Return>", lambda _event: self.try_login())

        ttk.Button(self.frame, text="Login", command=self.try_login).grid(
            row=6,
            column=0,
            sticky="ew",
            pady=(0, 10),
        )

        ttk.Label(
            self.frame,
            textvariable=self.error_var,
            foreground="#b00020",
        ).grid(row=7, column=0, sticky="w")

        self.username_entry.focus_set()

    def try_login(self) -> None:
        username = self.username_var.get().strip()
        password = self.password_var.get()
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            self.frame.destroy()
            self.on_success()
            return

        self.error_var.set("Invalid username or password.")
        self.password_var.set("")
        self.password_entry.focus_set()


class AttendanceApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Attendance Manager")
        self.root.geometry("1260x780")
        self.root.minsize(1120, 700)

        self.firebase = FirebaseService()
        self.face_service = FaceService()
        self.sms_provider = create_sms_provider()

        self.all_students = []
        self.students = []
        self.student_by_id = {}
        self.filtered_students = []
        self.class_sections = []

        self.profile_frame = None
        self.profile_preview = None
        self.profile_sample_bytes = []

        self.session_id = None
        self.session_class_filter = ""
        self.current_roster = []
        self.camera = None
        self.video_running = False
        self.current_video_image = None
        self.present_students = {}
        self.attendance_status = {}
        self.recognition_candidate_id = None
        self.recognition_candidate_frames = 0
        self.mark_lock = threading.Lock()

        self._configure_style()
        self._build_ui()
        self.refresh_students()
        self.refresh_reports()

    def _configure_style(self) -> None:
        style = ttk.Style()
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Metric.TLabel", font=("Segoe UI", 18, "bold"))
        style.configure("Danger.TButton", foreground="#8a0000")

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=0, column=0, sticky="nsew")

        self.dashboard_tab = ttk.Frame(self.notebook, padding=14)
        self.profile_tab = ttk.Frame(self.notebook, padding=14)
        self.session_tab = ttk.Frame(self.notebook, padding=14)
        self.reports_tab = ttk.Frame(self.notebook, padding=14)

        self.notebook.add(self.dashboard_tab, text="Dashboard")
        self.notebook.add(self.profile_tab, text="Students")
        self.notebook.add(self.session_tab, text="Live Attendance")
        self.notebook.add(self.reports_tab, text="Reports")

        self._build_dashboard_tab()
        self._build_profile_tab()
        self._build_session_tab()
        self._build_reports_tab()

        self.status_text = tk.StringVar()
        status = ttk.Label(
            self.root,
            textvariable=self.status_text,
            anchor="w",
            padding=(10, 6),
        )
        status.grid(row=1, column=0, sticky="ew")
        self.set_status(
            f"{self.firebase.status_message} | SMS provider: {self.sms_provider.name}"
        )

    def _build_dashboard_tab(self) -> None:
        self.dashboard_tab.columnconfigure((0, 1, 2), weight=1)

        ttk.Label(
            self.dashboard_tab,
            text="Operations Dashboard",
            style="Title.TLabel",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.dashboard_vars = {
            "active_students": tk.StringVar(value="0"),
            "archived_students": tk.StringVar(value="0"),
            "total_sessions": tk.StringVar(value="0"),
            "running_sessions": tk.StringVar(value="0"),
            "latest_session": tk.StringVar(value="No session yet"),
            "backend": tk.StringVar(value="local"),
        }

        cards = [
            ("Active Students", "active_students"),
            ("Archived Profiles", "archived_students"),
            ("Sessions", "total_sessions"),
            ("Running Sessions", "running_sessions"),
            ("Latest Session", "latest_session"),
            ("Storage Backend", "backend"),
        ]
        for index, (label, key) in enumerate(cards):
            frame = ttk.LabelFrame(self.dashboard_tab, text=label, padding=14)
            frame.grid(
                row=1 + index // 3,
                column=index % 3,
                sticky="ew",
                padx=6,
                pady=6,
            )
            ttk.Label(
                frame,
                textvariable=self.dashboard_vars[key],
                style="Metric.TLabel",
            ).grid(row=0, column=0, sticky="w")

        actions = ttk.Frame(self.dashboard_tab)
        actions.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(14, 0))
        ttk.Button(actions, text="Refresh Data", command=self.refresh_all).grid(
            row=0,
            column=0,
            padx=(0, 8),
        )
        ttk.Button(actions, text="Export Students CSV", command=self.export_students).grid(
            row=0,
            column=1,
            padx=(0, 8),
        )
        ttk.Button(actions, text="Export Attendance Sheet", command=self.export_attendance_sheet).grid(
            row=0,
            column=2,
            padx=(0, 8),
        )
        ttk.Button(actions, text="Open Live Attendance", command=self._open_session_tab).grid(
            row=0,
            column=3,
        )

        system = ttk.LabelFrame(self.dashboard_tab, text="System Status", padding=12)
        system.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(18, 0))
        system.columnconfigure(0, weight=1)
        self.system_status_var = tk.StringVar()
        ttk.Label(system, textvariable=self.system_status_var, wraplength=1000).grid(
            row=0,
            column=0,
            sticky="w",
        )

    def _build_profile_tab(self) -> None:
        self.profile_tab.columnconfigure(0, weight=0)
        self.profile_tab.columnconfigure(1, weight=1)
        self.profile_tab.rowconfigure(0, weight=1)

        form = ttk.LabelFrame(self.profile_tab, text="Student Profile", padding=12)
        form.grid(row=0, column=0, sticky="nsw", padx=(0, 14))
        form.columnconfigure(0, weight=1)

        self.roll_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.class_var = tk.StringVar()
        self.parents_var = tk.StringVar()
        self.notes_var = tk.StringVar()
        self.profile_status_var = tk.StringVar(value="New active profile")

        fields = [
            ("Roll number", self.roll_var),
            ("Student name", self.name_var),
            ("Class / section", self.class_var),
            ("Parent numbers", self.parents_var),
            ("Notes", self.notes_var),
        ]
        for row, (label, variable) in enumerate(fields):
            ttk.Label(form, text=label).grid(row=row * 2, column=0, sticky="w")
            entry = ttk.Entry(form, textvariable=variable, width=34)
            entry.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(2, 9))

        ttk.Label(form, textvariable=self.profile_status_var).grid(
            row=10,
            column=0,
            sticky="w",
            pady=(0, 8),
        )

        self.photo_label = ttk.Label(form, text="No face samples captured", anchor="center")
        self.photo_label.grid(row=11, column=0, sticky="ew", pady=(0, 10))

        actions = ttk.Frame(form)
        actions.grid(row=12, column=0, sticky="ew")
        actions.columnconfigure((0, 1), weight=1)
        ttk.Button(actions, text="Capture Face Samples", command=self.capture_profile_photo).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 5),
        )
        ttk.Button(actions, text="Save Profile", command=self.save_profile).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(5, 0),
        )

        lifecycle = ttk.Frame(form)
        lifecycle.grid(row=13, column=0, sticky="ew", pady=(10, 0))
        lifecycle.columnconfigure((0, 1), weight=1)
        ttk.Button(lifecycle, text="Clear", command=self.clear_profile_form).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 5),
        )
        ttk.Button(lifecycle, text="Archive / Restore", command=self.toggle_archive_profile).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(5, 0),
        )
        ttk.Button(
            form,
            text="Delete Permanently",
            style="Danger.TButton",
            command=self.delete_profile,
        ).grid(row=14, column=0, sticky="ew", pady=(10, 0))

        list_area = ttk.Frame(self.profile_tab)
        list_area.grid(row=0, column=1, sticky="nsew")
        list_area.columnconfigure(0, weight=1)
        list_area.rowconfigure(2, weight=1)

        toolbar = ttk.Frame(list_area)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text="Search").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.student_search_var = tk.StringVar()
        self.student_search_var.trace_add("write", lambda *_args: self.populate_students_tree())
        ttk.Entry(toolbar, textvariable=self.student_search_var).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(0, 8),
        )
        self.include_archived_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toolbar,
            text="Show archived",
            variable=self.include_archived_var,
            command=self.refresh_students,
        ).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(toolbar, text="Refresh", command=self.refresh_students).grid(
            row=0,
            column=3,
        )

        self.student_count_var = tk.StringVar(value="0 students")
        ttk.Label(list_area, textvariable=self.student_count_var).grid(
            row=1,
            column=0,
            sticky="w",
            pady=(0, 6),
        )

        columns = ("roll", "name", "class", "parents", "status", "samples")
        self.students_tree = ttk.Treeview(
            list_area,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        headings = {
            "roll": "Roll",
            "name": "Name",
            "class": "Class",
            "parents": "Parent numbers",
            "status": "Status",
            "samples": "Samples",
        }
        widths = {
            "roll": 90,
            "name": 210,
            "class": 120,
            "parents": 220,
            "status": 90,
            "samples": 80,
        }
        for column in columns:
            self.students_tree.heading(column, text=headings[column])
            self.students_tree.column(column, width=widths[column], anchor="w")
        self.students_tree.grid(row=2, column=0, sticky="nsew")
        self.students_tree.bind("<<TreeviewSelect>>", self.load_selected_student)

        scrollbar = ttk.Scrollbar(
            list_area,
            orient="vertical",
            command=self.students_tree.yview,
        )
        scrollbar.grid(row=2, column=1, sticky="ns")
        self.students_tree.configure(yscrollcommand=scrollbar.set)

    def _build_session_tab(self) -> None:
        self.session_tab.columnconfigure(0, weight=1)
        self.session_tab.columnconfigure(1, weight=0)
        self.session_tab.rowconfigure(1, weight=1)

        controls = ttk.Frame(self.session_tab)
        controls.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ttk.Label(controls, text="Class").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.session_class_var = tk.StringVar(value="All classes")
        self.session_class_combo = ttk.Combobox(
            controls,
            textvariable=self.session_class_var,
            state="readonly",
            width=20,
            values=["All classes"],
        )
        self.session_class_combo.grid(row=0, column=1, padx=(0, 10))
        ttk.Button(controls, text="Start Session", command=self.start_session).grid(
            row=0,
            column=2,
            padx=(0, 8),
        )
        ttk.Button(controls, text="End Session", command=self.end_session).grid(
            row=0,
            column=3,
            padx=(0, 8),
        )
        ttk.Button(controls, text="Reload Students", command=self.refresh_students).grid(
            row=0,
            column=4,
            padx=(0, 8),
        )
        self.send_sms_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            controls,
            text="Send absent SMS on end",
            variable=self.send_sms_var,
        ).grid(row=0, column=5, padx=(0, 8))

        self.session_info_var = tk.StringVar(value="No active session")
        ttk.Label(controls, textvariable=self.session_info_var).grid(
            row=0,
            column=6,
            sticky="w",
            padx=(10, 0),
        )

        video_frame = ttk.LabelFrame(self.session_tab, text="Camera Recognition", padding=8)
        video_frame.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        video_frame.columnconfigure(0, weight=1)
        video_frame.rowconfigure(0, weight=1)
        self.video_label = ttk.Label(video_frame, anchor="center")
        self.video_label.grid(row=0, column=0, sticky="nsew")

        side = ttk.Frame(self.session_tab)
        side.grid(row=1, column=1, sticky="ns")
        side.rowconfigure(3, weight=1)

        self.last_seen_var = tk.StringVar(value="Waiting for session")
        ttk.Label(side, textvariable=self.last_seen_var, font=("Segoe UI", 12, "bold")).grid(
            row=0,
            column=0,
            sticky="ew",
            pady=(0, 8),
        )

        self.session_counts_var = tk.StringVar(value="Present 0 | Absent 0 | Roster 0")
        ttk.Label(side, textvariable=self.session_counts_var).grid(
            row=1,
            column=0,
            sticky="w",
            pady=(0, 8),
        )

        manual = ttk.Frame(side)
        manual.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        manual.columnconfigure((0, 1), weight=1)
        ttk.Button(manual, text="Manual Present", command=self.manual_mark_present).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 5),
        )
        ttk.Button(manual, text="Manual Absent", command=self.manual_mark_absent).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(5, 0),
        )

        columns = ("roll", "name", "status", "time")
        self.roster_tree = ttk.Treeview(side, columns=columns, show="headings", height=20)
        self.roster_tree.heading("roll", text="Roll")
        self.roster_tree.heading("name", text="Name")
        self.roster_tree.heading("status", text="Status")
        self.roster_tree.heading("time", text="Time")
        self.roster_tree.column("roll", width=78)
        self.roster_tree.column("name", width=180)
        self.roster_tree.column("status", width=90)
        self.roster_tree.column("time", width=90)
        self.roster_tree.grid(row=3, column=0, sticky="nsew")

        self.message_log = tk.Text(side, height=8, width=58, wrap="word")
        self.message_log.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.message_log.insert("end", "Session log will appear here.\n")
        self.message_log.configure(state="disabled")

    def _build_reports_tab(self) -> None:
        self.reports_tab.columnconfigure(0, weight=0)
        self.reports_tab.columnconfigure(1, weight=1)
        self.reports_tab.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self.reports_tab)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Button(toolbar, text="Refresh Reports", command=self.refresh_reports).grid(
            row=0,
            column=0,
            padx=(0, 8),
        )
        ttk.Button(toolbar, text="Export Selected Session", command=self.export_selected_session).grid(
            row=0,
            column=1,
            padx=(0, 8),
        )
        ttk.Button(toolbar, text="Export Master Attendance Sheet", command=self.export_attendance_sheet).grid(
            row=0,
            column=2,
            padx=(0, 8),
        )
        ttk.Button(toolbar, text="Send SMS To Selected Absentees", command=self.resend_selected_absent_sms).grid(
            row=0,
            column=3,
        )

        session_frame = ttk.LabelFrame(self.reports_tab, text="Sessions", padding=8)
        session_frame.grid(row=1, column=0, sticky="nsw", padx=(0, 12))
        session_frame.rowconfigure(0, weight=1)

        session_columns = ("started", "class", "status", "present", "absent")
        self.sessions_tree = ttk.Treeview(
            session_frame,
            columns=session_columns,
            show="tree headings",
            selectmode="browse",
            height=24,
        )
        self.sessions_tree.heading("#0", text="Session ID")
        self.sessions_tree.column("#0", width=145)
        for column, label, width in [
            ("started", "Started", 150),
            ("class", "Class", 110),
            ("status", "Status", 80),
            ("present", "Present", 70),
            ("absent", "Absent", 70),
        ]:
            self.sessions_tree.heading(column, text=label)
            self.sessions_tree.column(column, width=width)
        self.sessions_tree.grid(row=0, column=0, sticky="ns")
        self.sessions_tree.bind("<<TreeviewSelect>>", self.load_selected_session_report)

        report_frame = ttk.LabelFrame(self.reports_tab, text="Attendance Records", padding=8)
        report_frame.grid(row=1, column=1, sticky="nsew")
        report_frame.columnconfigure(0, weight=1)
        report_frame.rowconfigure(1, weight=1)

        self.report_summary_var = tk.StringVar(value="Select a session to view records.")
        ttk.Label(report_frame, textvariable=self.report_summary_var).grid(
            row=0,
            column=0,
            sticky="w",
            pady=(0, 8),
        )

        record_columns = ("status", "roll", "name", "class", "method", "time")
        self.records_tree = ttk.Treeview(
            report_frame,
            columns=record_columns,
            show="headings",
            selectmode="extended",
        )
        for column, label, width in [
            ("status", "Status", 90),
            ("roll", "Roll", 90),
            ("name", "Name", 220),
            ("class", "Class", 120),
            ("method", "Method", 120),
            ("time", "Marked at", 160),
        ]:
            self.records_tree.heading(column, text=label)
            self.records_tree.column(column, width=width)
        self.records_tree.grid(row=1, column=0, sticky="nsew")

    def _open_session_tab(self) -> None:
        self.notebook.select(self.session_tab)

    def set_status(self, text: str) -> None:
        self.status_text.set(text)

    def log_message(self, text: str) -> None:
        self.message_log.configure(state="normal")
        self.message_log.insert("end", text + "\n")
        self.message_log.see("end")
        self.message_log.configure(state="disabled")

    def refresh_all(self) -> None:
        self.refresh_students()
        self.refresh_reports()
        self._refresh_dashboard()

    def refresh_students(self) -> None:
        try:
            self.all_students = self.firebase.list_students(include_archived=True)
            include_archived = self.include_archived_var.get()
            self.students = [
                student
                for student in self.all_students
                if include_archived
                or (student.get("active", True) and not student.get("archived", False))
            ]
            self.student_by_id = {
                student["student_id"]: student
                for student in self.all_students
            }
            active_students = [
                student
                for student in self.all_students
                if student.get("active", True) and not student.get("archived", False)
            ]
            trained_count = self.face_service.train(active_students)
            self.class_sections = sorted(
                {
                    student.get("class_section", "").strip()
                    for student in active_students
                    if student.get("class_section", "").strip()
                }
            )
            self.session_class_combo.configure(values=["All classes", *self.class_sections])
            if self.session_class_var.get() not in ["All classes", *self.class_sections]:
                self.session_class_var.set("All classes")
        except Exception as exc:
            messagebox.showerror("Refresh failed", str(exc))
            return

        self.populate_students_tree()
        self._refresh_dashboard()
        self.set_status(
            f"{len(active_students)} active students | {trained_count} face samples trained"
        )

    def populate_students_tree(self) -> None:
        query = self.student_search_var.get().strip().lower()
        self.filtered_students = []
        for student in self.students:
            haystack = " ".join(
                [
                    student.get("roll_number", ""),
                    student.get("full_name", ""),
                    student.get("class_section", ""),
                    ", ".join(student.get("parent_phones", [])),
                ]
            ).lower()
            if query and query not in haystack:
                continue
            self.filtered_students.append(student)

        for item in self.students_tree.get_children():
            self.students_tree.delete(item)
        for student in self.filtered_students:
            archived = student.get("archived", False) or not student.get("active", True)
            sample_count = len(student.get("face_samples_base64") or [])
            self.students_tree.insert(
                "",
                "end",
                iid=student["student_id"],
                values=(
                    student.get("roll_number", ""),
                    student.get("full_name", ""),
                    student.get("class_section", ""),
                    ", ".join(student.get("parent_phones", [])),
                    "Archived" if archived else "Active",
                    sample_count or ("1" if student.get("photo_base64") else "0"),
                ),
            )
        self.student_count_var.set(f"{len(self.filtered_students)} profiles shown")

    def _refresh_dashboard(self) -> None:
        try:
            summary = self.firebase.dashboard_summary()
        except Exception as exc:
            self.system_status_var.set(f"Dashboard refresh failed: {exc}")
            return

        latest = summary.get("latest_session")
        latest_text = "No session yet"
        if latest:
            latest_text = (
                f"{latest.get('session_id', '')} "
                f"({latest.get('present_count', 0)} present, "
                f"{latest.get('absent_count', 0)} absent)"
            )

        self.dashboard_vars["active_students"].set(str(summary["active_students"]))
        self.dashboard_vars["archived_students"].set(str(summary["archived_students"]))
        self.dashboard_vars["total_sessions"].set(str(summary["total_sessions"]))
        self.dashboard_vars["running_sessions"].set(str(summary["running_sessions"]))
        self.dashboard_vars["latest_session"].set(latest_text)
        self.dashboard_vars["backend"].set(summary["backend"])
        self.system_status_var.set(
            f"{summary['status_message']} | SMS provider: {self.sms_provider.name}"
        )

    def capture_profile_photo(self) -> None:
        try:
            frame, sample_bytes = capture_profile_samples(CAMERA_INDEX)
        except Exception as exc:
            messagebox.showerror("Camera error", str(exc))
            return

        if frame is None or not sample_bytes:
            self.set_status("Face sample capture cancelled")
            return

        self.profile_frame = frame
        self.profile_sample_bytes = sample_bytes
        preview = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(preview)
        image.thumbnail((220, 160))
        self.profile_preview = ImageTk.PhotoImage(image)
        self.photo_label.configure(image=self.profile_preview, text="")
        self.set_status(f"{len(sample_bytes)} face samples captured.")

    def _parse_parent_numbers(self) -> list:
        return [
            number.strip()
            for number in self.parents_var.get().replace(";", ",").split(",")
            if number.strip()
        ]

    def save_profile(self) -> None:
        roll = self.roll_var.get().strip()
        name = self.name_var.get().strip()
        parent_numbers = self._parse_parent_numbers()
        if not roll or not name:
            messagebox.showwarning("Missing details", "Roll number and student name are required.")
            return
        if not parent_numbers:
            messagebox.showwarning("Missing details", "At least one parent number is required.")
            return

        selected = self.students_tree.selection()
        existing_id = selected[0] if selected else None
        if existing_id:
            existing = self.student_by_id.get(existing_id)
            if existing and existing.get("roll_number", "").strip() != roll:
                messagebox.showwarning(
                    "Roll number change blocked",
                    "Create a new profile to change a roll number. This keeps reports stable.",
                )
                return

        face_samples = list(self.profile_sample_bytes)
        photo_bytes = face_samples[0] if face_samples else None
        if not face_samples and not existing_id:
            messagebox.showwarning("Photo required", "Capture face samples before saving.")
            return

        try:
            student = self.firebase.upsert_student(
                roll_number=roll,
                full_name=name,
                class_section=self.class_var.get(),
                parent_phones=parent_numbers,
                notes=self.notes_var.get(),
                photo_bytes=photo_bytes,
                face_sample_bytes=face_samples or None,
            )
            if face_samples:
                self.face_service.save_local_face_samples(student["student_id"], face_samples)
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))
            return

        self.clear_profile_form()
        self.refresh_students()
        self.set_status(f"Saved profile: {student['roll_number']} - {student['full_name']}")

    def clear_profile_form(self) -> None:
        for variable in (
            self.roll_var,
            self.name_var,
            self.class_var,
            self.parents_var,
            self.notes_var,
        ):
            variable.set("")
        self.profile_frame = None
        self.profile_preview = None
        self.profile_sample_bytes = []
        self.photo_label.configure(image="", text="No face samples captured")
        self.profile_status_var.set("New active profile")
        for item in self.students_tree.selection():
            self.students_tree.selection_remove(item)

    def load_selected_student(self, _event=None) -> None:
        selected = self.students_tree.selection()
        if not selected:
            return
        student = self.student_by_id.get(selected[0])
        if not student:
            return
        archived = student.get("archived", False) or not student.get("active", True)
        self.roll_var.set(student.get("roll_number", ""))
        self.name_var.set(student.get("full_name", ""))
        self.class_var.set(student.get("class_section", ""))
        self.parents_var.set(", ".join(student.get("parent_phones", [])))
        self.notes_var.set(student.get("notes", ""))
        self.profile_frame = None
        self.profile_sample_bytes = []
        self.profile_status_var.set("Archived profile" if archived else "Active profile")
        sample_count = len(student.get("face_samples_base64") or [])
        self.photo_label.configure(
            image="",
            text=f"Saved face samples: {sample_count or ('1' if student.get('photo_base64') else '0')}",
        )

    def _selected_profile_id(self) -> str | None:
        selected = self.students_tree.selection()
        return selected[0] if selected else None

    def toggle_archive_profile(self) -> None:
        student_id = self._selected_profile_id()
        if not student_id:
            messagebox.showinfo("Select profile", "Select a student profile first.")
            return
        student = self.student_by_id.get(student_id)
        if not student:
            return
        currently_archived = student.get("archived", False) or not student.get("active", True)
        action = "restore" if currently_archived else "archive"
        if not messagebox.askyesno(
            "Confirm profile change",
            f"Do you want to {action} {student.get('full_name', 'this student')}?",
        ):
            return
        try:
            self.firebase.set_student_archived(student_id, not currently_archived)
        except Exception as exc:
            messagebox.showerror("Profile update failed", str(exc))
            return
        self.clear_profile_form()
        self.refresh_students()

    def delete_profile(self) -> None:
        student_id = self._selected_profile_id()
        if not student_id:
            messagebox.showinfo("Select profile", "Select a student profile first.")
            return
        student = self.student_by_id.get(student_id)
        if not student:
            return
        if not messagebox.askyesno(
            "Delete permanently",
            (
                f"Permanently delete {student.get('full_name', 'this student')}?\n\n"
                "Archiving is safer. Permanent delete removes the profile from storage."
            ),
        ):
            return
        try:
            self.firebase.delete_student(student_id)
        except Exception as exc:
            messagebox.showerror("Delete failed", str(exc))
            return
        self.clear_profile_form()
        self.refresh_students()
        self.set_status("Profile deleted permanently.")

    def _active_students_for_session(self) -> list:
        class_choice = self.session_class_var.get()
        class_filter = "" if class_choice == "All classes" else class_choice
        return [
            student
            for student in self.all_students
            if student.get("active", True)
            and not student.get("archived", False)
            and (not class_filter or student.get("class_section", "") == class_filter)
        ]

    def start_session(self) -> None:
        if self.video_running:
            return
        self.refresh_students()
        self.current_roster = self._active_students_for_session()
        if not self.current_roster:
            messagebox.showwarning("No students", "No active students match this class filter.")
            return

        trained_count = self.face_service.train(self.current_roster)
        if trained_count == 0:
            messagebox.showwarning("No faces", "No trained face samples found for this roster.")
            return

        self.session_class_filter = (
            "" if self.session_class_var.get() == "All classes" else self.session_class_var.get()
        )
        try:
            self.session_id = self.firebase.create_session(
                class_section=self.session_class_filter,
                roster_count=len(self.current_roster),
            )
            self.camera = cv2.VideoCapture(CAMERA_INDEX)
            if not self.camera.isOpened():
                raise RuntimeError("Could not open webcam.")
        except Exception as exc:
            messagebox.showerror("Session failed", str(exc))
            self.session_id = None
            return

        self.present_students.clear()
        self.attendance_status.clear()
        self.recognition_candidate_id = None
        self.recognition_candidate_frames = 0
        self._populate_roster_tree()
        self.video_running = True
        self.session_info_var.set(f"Session: {self.session_id}")
        self.last_seen_var.set("Waiting for student")
        self.log_message(f"Started session {self.session_id}")
        self.update_session_counts()
        self.update_video_frame()

    def _populate_roster_tree(self) -> None:
        for item in self.roster_tree.get_children():
            self.roster_tree.delete(item)
        for student in self.current_roster:
            self.roster_tree.insert(
                "",
                "end",
                iid=student["student_id"],
                values=(
                    student.get("roll_number", ""),
                    student.get("full_name", ""),
                    "Waiting",
                    "",
                ),
            )

    def update_video_frame(self) -> None:
        if not self.video_running or self.camera is None:
            return

        ok, frame = self.camera.read()
        if ok:
            result = self.face_service.recognize(frame)
            stable_student = self._stable_recognition(result)
            display_result = self._display_result(result, stable_student)
            self._draw_recognition(frame, display_result)
            if stable_student:
                self._mark_student(stable_student, "present", "face")
                self.recognition_candidate_id = None
                self.recognition_candidate_frames = 0

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            image.thumbnail((780, 540))
            self.current_video_image = ImageTk.PhotoImage(image)
            self.video_label.configure(image=self.current_video_image)

        self.root.after(30, self.update_video_frame)

    def _stable_recognition(self, result) -> dict | None:
        if not result.student:
            self.recognition_candidate_id = None
            self.recognition_candidate_frames = 0
            return None

        student_id = result.student["student_id"]
        if student_id == self.recognition_candidate_id:
            self.recognition_candidate_frames += 1
        else:
            self.recognition_candidate_id = student_id
            self.recognition_candidate_frames = 1

        if self.recognition_candidate_frames >= RECOGNITION_STABLE_FRAMES:
            return result.student
        return None

    def _display_result(self, result, stable_student):
        if stable_student:
            return RecognitionResult(
                stable_student,
                result.confidence,
                result.box,
                "Recognized",
            )

        if result.student:
            return RecognitionResult(
                None,
                result.confidence,
                result.box,
                (
                    f"Checking {result.student['roll_number']} "
                    f"{self.recognition_candidate_frames}/{RECOGNITION_STABLE_FRAMES}"
                ),
            )

        return result

    def _draw_recognition(self, frame, result) -> None:
        if result.box is None:
            cv2.putText(
                frame,
                "Show student face",
                (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                (255, 255, 255),
                2,
            )
            return

        x, y, w, h = result.box
        checking = result.message.startswith("Checking")
        if result.student:
            color = (30, 190, 70)
        elif checking:
            color = (0, 190, 255)
        else:
            color = (30, 80, 220)
        cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)

        if result.student:
            label = f"{result.student['roll_number']} - {result.student['full_name']}"
        else:
            label = result.message
            if result.confidence is not None:
                label += f" ({result.confidence:.1f})"

        cv2.putText(
            frame,
            label,
            (x, max(30, y - 10)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            color,
            2,
        )

    def _selected_roster_student(self) -> dict | None:
        selected = self.roster_tree.selection()
        if not selected:
            return None
        student_id = selected[0]
        return next(
            (student for student in self.current_roster if student["student_id"] == student_id),
            None,
        )

    def manual_mark_present(self) -> None:
        student = self._selected_roster_student()
        if not student:
            messagebox.showinfo("Select student", "Select a roster student first.")
            return
        self._mark_student(student, "present", "manual")

    def manual_mark_absent(self) -> None:
        student = self._selected_roster_student()
        if not student:
            messagebox.showinfo("Select student", "Select a roster student first.")
            return
        self._mark_student(student, "absent", "manual")

    def _mark_student(self, student: dict, status: str, method: str) -> None:
        if not self.session_id:
            messagebox.showinfo("No session", "Start a session first.")
            return

        student_id = student["student_id"]
        marked_at = datetime.now().strftime("%H:%M:%S")
        with self.mark_lock:
            if status == "present" and self.attendance_status.get(student_id, {}).get("status") == "present":
                return
            self.attendance_status[student_id] = {
                "status": status,
                "method": method,
                "time": marked_at,
            }
            if status == "present":
                self.present_students[student_id] = marked_at
            else:
                self.present_students.pop(student_id, None)

        try:
            self.firebase.mark_attendance(self.session_id, student, status, method)
        except Exception as exc:
            self.log_message(f"Firebase mark failed for {student['roll_number']}: {exc}")

        if self.roster_tree.exists(student_id):
            self.roster_tree.item(
                student_id,
                values=(
                    student.get("roll_number", ""),
                    student.get("full_name", ""),
                    status.title(),
                    marked_at,
                ),
            )
        self.last_seen_var.set(
            f"{status.title()}: {student['roll_number']} - {student['full_name']}"
        )
        self.update_session_counts()

    def update_session_counts(self) -> None:
        present_count = len(
            [
                item
                for item in self.attendance_status.values()
                if item.get("status") == "present"
            ]
        )
        absent_count = len(
            [
                item
                for item in self.attendance_status.values()
                if item.get("status") == "absent"
            ]
        )
        self.session_counts_var.set(
            f"Present {present_count} | Absent {absent_count} | Roster {len(self.current_roster)}"
        )

    def end_session(self) -> None:
        if not self.session_id:
            messagebox.showinfo("No session", "Start a session first.")
            return

        if not messagebox.askyesno(
            "End session",
            "End this attendance session and finalize absentees?",
        ):
            return

        self.video_running = False
        if self.camera is not None:
            self.camera.release()
            self.camera = None

        absent_students = []
        for student in self.current_roster:
            current = self.attendance_status.get(student["student_id"], {}).get("status")
            if current != "present":
                absent_students.append(student)
                if current != "absent":
                    self._mark_student(student, "absent", "session_end")

        present_count = len(self.current_roster) - len(absent_students)
        absent_count = len(absent_students)
        try:
            self.firebase.end_session(self.session_id, present_count, absent_count)
        except Exception as exc:
            self.log_message(f"Session close failed: {exc}")

        if self.send_sms_var.get():
            self._send_absent_messages(absent_students, self.session_id)

        self.log_message(
            f"Ended session {self.session_id}: {present_count} present, {absent_count} absent"
        )
        self.session_info_var.set("No active session")
        self.last_seen_var.set("Session ended")
        ended_id = self.session_id
        self.session_id = None
        self.refresh_reports(select_session_id=ended_id)
        self._refresh_dashboard()

    def _send_absent_messages(self, absent_students: list, session_id: str) -> None:
        for student in absent_students:
            phones = student.get("parent_phones", [])
            if not phones:
                self.log_message(f"No parent number for {student['roll_number']}")
                continue

            message = (
                f"Attendance alert: {student['full_name']} "
                f"(Roll {student['roll_number']}) is absent today."
            )
            for phone in phones:
                result = self.sms_provider.send_sms(phone, message)
                self.firebase.save_message_log(
                    session_id=session_id,
                    student=student,
                    phone=phone,
                    message=message,
                    provider=self.sms_provider.name,
                    success=result.success,
                    detail=result.detail,
                )
                prefix = "SMS ready" if result.success else "SMS failed"
                self.log_message(
                    f"{prefix} for {student['roll_number']} to {phone}: {result.detail}"
                )

    def refresh_reports(self, select_session_id: str | None = None) -> None:
        try:
            self.sessions = self.firebase.list_sessions()
        except Exception as exc:
            messagebox.showerror("Reports failed", str(exc))
            return

        for item in self.sessions_tree.get_children():
            self.sessions_tree.delete(item)
        for session in self.sessions:
            session_id = session.get("session_id", "")
            self.sessions_tree.insert(
                "",
                "end",
                iid=session_id,
                text=session_id,
                values=(
                    session.get("started_at", ""),
                    session.get("class_section", "") or "All",
                    session.get("status", ""),
                    session.get("present_count", 0),
                    session.get("absent_count", 0),
                ),
            )
        if select_session_id and self.sessions_tree.exists(select_session_id):
            self.sessions_tree.selection_set(select_session_id)
            self.sessions_tree.focus(select_session_id)
            self.load_selected_session_report()

    def _selected_session_id(self) -> str | None:
        selected = self.sessions_tree.selection()
        return selected[0] if selected else None

    def load_selected_session_report(self, _event=None) -> None:
        session_id = self._selected_session_id()
        if not session_id:
            return
        try:
            records = self.firebase.get_session_attendance(session_id)
        except Exception as exc:
            messagebox.showerror("Report load failed", str(exc))
            return

        for item in self.records_tree.get_children():
            self.records_tree.delete(item)
        for record in records:
            self.records_tree.insert(
                "",
                "end",
                iid=record.get("student_id", "") + "_" + record.get("status", ""),
                values=(
                    record.get("status", "").title(),
                    record.get("roll_number", ""),
                    record.get("full_name", ""),
                    record.get("class_section", ""),
                    record.get("method", ""),
                    record.get("marked_at", ""),
                ),
            )
        present = len([record for record in records if record.get("status") == "present"])
        absent = len([record for record in records if record.get("status") == "absent"])
        self.report_summary_var.set(
            f"Session {session_id}: {present} present, {absent} absent, {len(records)} records"
        )

    def export_students(self) -> None:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = EXPORT_DIR / f"students_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        rows = self.firebase.list_students(include_archived=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "roll_number",
                    "full_name",
                    "class_section",
                    "parent_phones",
                    "active",
                    "archived",
                    "created_at",
                    "updated_at",
                    "notes",
                ],
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        "roll_number": row.get("roll_number", ""),
                        "full_name": row.get("full_name", ""),
                        "class_section": row.get("class_section", ""),
                        "parent_phones": ", ".join(row.get("parent_phones", [])),
                        "active": row.get("active", True),
                        "archived": row.get("archived", False),
                        "created_at": row.get("created_at", ""),
                        "updated_at": row.get("updated_at", ""),
                        "notes": row.get("notes", ""),
                    }
                )
        self.set_status(f"Exported students CSV: {path}")
        messagebox.showinfo("Export complete", f"Saved:\n{path}")

    def export_selected_session(self) -> None:
        session_id = self._selected_session_id()
        if not session_id:
            messagebox.showinfo("Select session", "Select a session first.")
            return
        records = self.firebase.get_session_attendance(session_id)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = EXPORT_DIR / f"session_{session_id}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "status",
                    "roll_number",
                    "full_name",
                    "class_section",
                    "method",
                    "marked_at",
                ],
            )
            writer.writeheader()
            for record in records:
                writer.writerow(
                    {
                        "status": record.get("status", ""),
                        "roll_number": record.get("roll_number", ""),
                        "full_name": record.get("full_name", ""),
                        "class_section": record.get("class_section", ""),
                        "method": record.get("method", ""),
                        "marked_at": record.get("marked_at", ""),
                    }
                )
        self.set_status(f"Exported session CSV: {path}")
        messagebox.showinfo("Export complete", f"Saved:\n{path}")

    def export_attendance_sheet(self) -> None:
        try:
            self.refresh_students()
            students = list(self.all_students)
            if not students:
                messagebox.showwarning("No students", "There are no students in the database.")
                return

            sessions = self.firebase.list_sessions(limit=500)
            if not sessions:
                messagebox.showwarning("No sessions", "There are no sessions recorded.")
                return

            # Sort sessions chronologically (oldest first)
            sessions = sorted(sessions, key=lambda s: s.get("started_at", ""))

            # Fetch all attendance records efficiently
            all_attendance = self.firebase.get_all_attendance_data()

            # Prepare headers
            base_headers = [
                "Student Name",
                "Roll Number",
                "Class/Section",
                "Sessions Present",
                "Total Sessions",
                "Attendance %",
            ]

            session_headers = []
            session_id_to_header = {}
            for session in sessions:
                s_id = session["session_id"]
                started_at = session.get("started_at", "")
                class_sec = session.get("class_section", "")

                try:
                    dt = datetime.fromisoformat(started_at)
                    date_str = dt.strftime("%Y-%m-%d %H:%M")
                except Exception:
                    date_str = started_at

                header = date_str
                if class_sec:
                    header += f" ({class_sec})"

                session_headers.append(header)
                session_id_to_header[s_id] = header

            fieldnames = base_headers + session_headers

            # Generate rows
            rows = []

            def student_sort_key(s):
                roll = s.get("roll_number", "")
                try:
                    roll_val = int(roll)
                except ValueError:
                    roll_val = roll
                return (s.get("class_section", "").lower(), roll_val)

            sorted_students = sorted(students, key=student_sort_key)

            for student in sorted_students:
                s_id = student["student_id"]
                s_class = student.get("class_section", "")
                is_archived = student.get("archived", False) or not student.get("active", True)
                
                name_display = student.get("full_name", "")
                if is_archived:
                    name_display += " (Archived)"

                present_count = 0
                eligible_sessions_count = 0
                student_session_vals = {}

                for session in sessions:
                    s_id_sess = session["session_id"]
                    header = session_id_to_header[s_id_sess]
                    sess_class = session.get("class_section", "")
                    sess_status = session.get("status", "")

                    is_in_roster = False
                    if not sess_class or sess_class == "All classes" or sess_class == s_class:
                        is_in_roster = True

                    # If student was registered AFTER the session started, they are not eligible
                    student_created_at = student.get("created_at", "")
                    session_started_at = session.get("started_at", "")
                    if student_created_at and session_started_at:
                        try:
                            if student_created_at > session_started_at:
                                is_in_roster = False
                        except Exception:
                            pass

                    status = all_attendance.get(s_id_sess, {}).get(s_id, "")
                    if status:
                        is_in_roster = True

                    if status == "present":
                        student_session_vals[header] = "PP"
                        present_count += 1
                        if is_in_roster:
                            eligible_sessions_count += 1
                    elif status == "absent":
                        student_session_vals[header] = "AA"
                        if is_in_roster:
                            eligible_sessions_count += 1
                    else:
                        # No attendance record
                        if is_in_roster:
                            if sess_status == "ended":
                                student_session_vals[header] = "AA"
                                eligible_sessions_count += 1
                            else:
                                # Still running
                                student_session_vals[header] = ""
                        else:
                            student_session_vals[header] = "-"

                attendance_pct = "0.0%"
                if eligible_sessions_count > 0:
                    attendance_pct = f"{(present_count / eligible_sessions_count) * 100:.1f}%"

                row = {
                    "Student Name": name_display,
                    "Roll Number": student.get("roll_number", ""),
                    "Class/Section": s_class,
                    "Sessions Present": present_count,
                    "Total Sessions": eligible_sessions_count,
                    "Attendance %": attendance_pct,
                }
                row.update(student_session_vals)
                rows.append(row)

            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            path = EXPORT_DIR / f"attendance_sheet_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                for row in rows:
                    writer.writerow(row)

            self.set_status(f"Exported attendance sheet CSV: {path}")
            messagebox.showinfo("Export complete", f"Saved master attendance sheet:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export failed", f"Failed to export master attendance sheet:\n{exc}")


    def resend_selected_absent_sms(self) -> None:
        session_id = self._selected_session_id()
        if not session_id:
            messagebox.showinfo("Select session", "Select a session first.")
            return
        records = self.firebase.get_session_attendance(session_id)
        absent_students = []
        for record in records:
            if record.get("status") != "absent":
                continue
            student = self.student_by_id.get(record.get("student_id"))
            if student:
                absent_students.append(student)
        if not absent_students:
            messagebox.showinfo("No absentees", "This session has no absent students with profiles.")
            return
        if not messagebox.askyesno(
            "Send absent SMS",
            f"Send SMS alerts for {len(absent_students)} absent students?",
        ):
            return
        self._send_absent_messages(absent_students, session_id)

    def on_close(self) -> None:
        self.video_running = False
        if self.camera is not None:
            self.camera.release()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    app_holder = {}

    def open_app() -> None:
        app = AttendanceApp(root)
        app_holder["app"] = app
        root.protocol("WM_DELETE_WINDOW", app.on_close)

    LoginScreen(root, open_app)
    root.mainloop()


if __name__ == "__main__":
    main()
