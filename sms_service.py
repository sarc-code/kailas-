import subprocess
import time
from dataclasses import dataclass
from typing import List

from config import ADB_AUTO_SEND, ADB_PATH, SMS_MODE


@dataclass
class SmsResult:
    success: bool
    detail: str


class SmsProvider:
    name = "base"

    def send_sms(self, phone: str, message: str) -> SmsResult:
        raise NotImplementedError


class ConsoleSmsProvider(SmsProvider):
    name = "console"

    def send_sms(self, phone: str, message: str) -> SmsResult:
        return SmsResult(True, f"Demo SMS to {phone}: {message}")


class AdbSmsProvider(SmsProvider):
    name = "adb-jio-phone"

    def __init__(self, adb_path: str = ADB_PATH, auto_send: bool = ADB_AUTO_SEND) -> None:
        self.adb_path = adb_path
        self.auto_send = auto_send

    def _run(self, args: List[str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

    def send_sms(self, phone: str, message: str) -> SmsResult:
        devices = self._run([self.adb_path, "devices"])
        if devices.returncode != 0:
            return SmsResult(False, f"ADB not available: {devices.stderr.strip()}")
        if "\tdevice" not in devices.stdout:
            return SmsResult(False, "No authorized Android phone found in adb devices.")

        command = [
            self.adb_path,
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.SENDTO",
            "-d",
            f"sms:{phone}",
            "--es",
            "sms_body",
            message,
        ]
        started = self._run(command)
        if started.returncode != 0:
            return SmsResult(False, started.stderr.strip() or started.stdout.strip())

        if self.auto_send:
            time.sleep(1.5)
            self._run([self.adb_path, "shell", "input", "keyevent", "22"])
            self._run([self.adb_path, "shell", "input", "keyevent", "66"])
            return SmsResult(True, "Opened SMS app and tried to press send automatically.")

        return SmsResult(True, "Opened SMS compose screen on the connected Jio phone.")


def create_sms_provider() -> SmsProvider:
    if SMS_MODE == "adb":
        return AdbSmsProvider()
    return ConsoleSmsProvider()
