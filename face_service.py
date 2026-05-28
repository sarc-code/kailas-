import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from config import FACE_CONFIDENCE_THRESHOLD, FACE_DIR, FACE_SAMPLE_COUNT


@dataclass
class RecognitionResult:
    student: Optional[Dict]
    confidence: Optional[float]
    box: Optional[Tuple[int, int, int, int]]
    message: str


class FaceService:
    def __init__(self) -> None:
        FACE_DIR.mkdir(parents=True, exist_ok=True)
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.detector = cv2.CascadeClassifier(cascade_path)
        self.threshold = FACE_CONFIDENCE_THRESHOLD
        self.students_by_label: Dict[int, Dict] = {}
        self.fallback_faces: List[Tuple[str, np.ndarray]] = []
        self.recognizer = self._create_recognizer()

    @property
    def recognizer_name(self) -> str:
        return "LBPH" if self.recognizer is not None else "simple fallback"

    def _create_recognizer(self):
        if hasattr(cv2, "face") and hasattr(cv2.face, "LBPHFaceRecognizer_create"):
            return cv2.face.LBPHFaceRecognizer_create()
        return None

    def detect_largest_face(self, frame) -> Tuple[Optional[np.ndarray], Optional[Tuple[int, int, int, int]]]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.detector.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(80, 80),
        )
        if len(faces) == 0:
            return None, None

        x, y, w, h = max(faces, key=lambda face: face[2] * face[3])
        face = gray[y : y + h, x : x + w]
        face = cv2.equalizeHist(cv2.resize(face, (200, 200)))
        return face, (x, y, w, h)

    def prepare_profile_photo(self, frame) -> bytes:
        face, _ = self.detect_largest_face(frame)
        if face is None:
            raise ValueError("No face detected. Please face the camera and capture again.")

        return self.face_to_jpeg_bytes(face)

    def face_to_jpeg_bytes(self, face) -> bytes:
        ok, encoded = cv2.imencode(".jpg", face)
        if not ok:
            raise ValueError("Could not encode face image.")
        return encoded.tobytes()

    def save_local_face(self, student_id: str, photo_bytes: bytes) -> None:
        path = FACE_DIR / f"{student_id}.jpg"
        path.write_bytes(photo_bytes)

    def save_local_face_samples(self, student_id: str, sample_bytes: List[bytes]) -> None:
        if not sample_bytes:
            return

        sample_dir = FACE_DIR / student_id
        sample_dir.mkdir(parents=True, exist_ok=True)
        for old_sample in sample_dir.glob("sample_*.jpg"):
            old_sample.unlink()

        for index, photo_bytes in enumerate(sample_bytes, start=1):
            (sample_dir / f"sample_{index:02d}.jpg").write_bytes(photo_bytes)

        self.save_local_face(student_id, sample_bytes[0])

    def _student_face_from_bytes(self, photo_bytes: bytes) -> Optional[np.ndarray]:
        array = np.frombuffer(photo_bytes, dtype=np.uint8)
        image = cv2.imdecode(array, cv2.IMREAD_GRAYSCALE)
        if image is None:
            return None
        return cv2.equalizeHist(cv2.resize(image, (200, 200)))

    def _load_student_faces(self, student: Dict) -> List[np.ndarray]:
        faces = []
        sample_dir = FACE_DIR / student["student_id"]
        if sample_dir.exists():
            for sample_path in sorted(sample_dir.glob("sample_*.jpg")):
                image = cv2.imread(str(sample_path), cv2.IMREAD_GRAYSCALE)
                if image is not None:
                    faces.append(cv2.equalizeHist(cv2.resize(image, (200, 200))))

        local_path = FACE_DIR / f"{student['student_id']}.jpg"
        if local_path.exists():
            image = cv2.imread(str(local_path), cv2.IMREAD_GRAYSCALE)
            if image is not None:
                faces.append(cv2.equalizeHist(cv2.resize(image, (200, 200))))

        remote_samples = student.get("face_samples_base64") or []
        decoded_samples = []
        for sample_base64 in remote_samples:
            try:
                photo_bytes = base64.b64decode(sample_base64)
            except (TypeError, ValueError):
                continue
            face = self._student_face_from_bytes(photo_bytes)
            if face is not None:
                faces.append(face)
                decoded_samples.append(photo_bytes)

        if decoded_samples and not sample_dir.exists():
            self.save_local_face_samples(student["student_id"], decoded_samples)

        photo_base64 = student.get("photo_base64")
        if photo_base64:
            try:
                photo_bytes = base64.b64decode(photo_base64)
            except (TypeError, ValueError):
                photo_bytes = None
            if photo_bytes is not None:
                face = self._student_face_from_bytes(photo_bytes)
                if face is not None:
                    faces.append(face)
                    if not local_path.exists():
                        self.save_local_face(student["student_id"], photo_bytes)

        return faces

    def train(self, students: List[Dict]) -> int:
        faces = []
        labels = []
        self.students_by_label.clear()
        self.fallback_faces.clear()

        for label, student in enumerate(students):
            student_faces = self._load_student_faces(student)
            if not student_faces:
                continue
            for face in student_faces:
                faces.append(face)
                labels.append(label)
                self.fallback_faces.append((student["student_id"], face))
            self.students_by_label[label] = student

        if self.recognizer is not None and faces:
            self.recognizer.train(faces, np.array(labels, dtype=np.int32))

        return len(faces)

    def recognize(self, frame) -> RecognitionResult:
        face, box = self.detect_largest_face(frame)
        if face is None:
            return RecognitionResult(None, None, None, "No face")

        if self.recognizer is not None and self.students_by_label:
            label, confidence = self.recognizer.predict(face)
            student = self.students_by_label.get(label)
            if student and confidence <= self.threshold:
                return RecognitionResult(student, float(confidence), box, "Recognized")
            return RecognitionResult(None, float(confidence), box, "Unknown")

        if self.fallback_faces:
            best_student_id = None
            best_score = float("inf")
            for student_id, saved_face in self.fallback_faces:
                score = float(np.mean((face.astype("float32") - saved_face.astype("float32")) ** 2))
                if score < best_score:
                    best_score = score
                    best_student_id = student_id

            if best_student_id and best_score < 1800:
                student = next(
                    (
                        saved_student
                        for saved_student in self.students_by_label.values()
                        if saved_student["student_id"] == best_student_id
                    ),
                    None,
                )
                if student:
                    return RecognitionResult(student, best_score, box, "Recognized")
            return RecognitionResult(None, best_score, box, "Unknown")

        return RecognitionResult(None, None, box, "No training data")


def capture_profile_samples(camera_index: int, sample_count: int = FACE_SAMPLE_COUNT):
    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        raise RuntimeError("Could not open webcam.")

    service = FaceService()
    captured_frame = None
    samples = []
    collecting = False
    frame_gap = 0
    window_name = "Capture Student Photo - SPACE start, ESC cancel"

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError("Could not read from webcam.")

            face, box = service.detect_largest_face(frame)
            display = frame.copy()
            if box is not None:
                x, y, w, h = box
                cv2.rectangle(display, (x, y), (x + w, y + h), (30, 180, 80), 2)

            if collecting and face is not None:
                frame_gap += 1
                if frame_gap >= 4:
                    samples.append(service.face_to_jpeg_bytes(face))
                    captured_frame = frame.copy()
                    frame_gap = 0
                if len(samples) >= sample_count:
                    break

            if collecting:
                text = f"Capturing samples: {len(samples)}/{sample_count}"
            else:
                text = "SPACE: capture samples  ESC: cancel"

            cv2.putText(
                display,
                text,
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (255, 255, 255),
                2,
            )
            cv2.imshow(window_name, display)
            key = cv2.waitKey(1) & 0xFF
            if key == 27:
                break
            if key == 32:
                collecting = True
                samples.clear()
                captured_frame = None
                frame_gap = 3
    finally:
        cap.release()
        cv2.destroyWindow(window_name)

    return captured_frame, samples


def capture_profile_frame(camera_index: int):
    frame, _samples = capture_profile_samples(camera_index, sample_count=1)
    return frame
