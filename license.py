"""دوره‌ی آزمایشی و لایسنس. لایسنس با کلید خصوصی فروشنده امضا می‌شود."""
import base64
import hashlib
import hmac
import json
import sys
import time
import uuid
from datetime import date
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)

PUBLIC_KEY = "lGt7xa9Xhyum0rnas4Im2PVSBaHBMviH8g+ddxYHm5w="
TRIAL_DAYS = 7
SELLER_CONTACT = ""  # مثلاً شماره تماس یا آیدی تلگرام فروشنده


def machine_id() -> str:
    raw = ""
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                                access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                raw = winreg.QueryValueEx(key, "MachineGuid")[0]
        except OSError:
            pass
    raw = raw or str(uuid.getnode())
    code = hashlib.sha256(("clickyar:" + raw).encode()).hexdigest()[:16].upper()
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


def verify(text: str, device: str, today: date):
    """برمی‌گرداند (معتبر است؟، توضیح)."""
    try:
        body, signature = "".join(text.split()).split(".")
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(signature, payload)
        product, licensed, expiry = payload.decode().split("|")
        end = date.fromisoformat(expiry) if expiry != "never" else None
    except (ValueError, InvalidSignature):
        return False, "کد لایسنس نادرست است"
    if product != "clickyar" or licensed != device:
        return False, "این لایسنس برای سیستم دیگری است"
    if end and today > end:
        return False, "مدت لایسنس تمام شده است"
    return True, f"لایسنس فعال تا {end}" if end else "لایسنس دائمی فعال است"


class License:
    """تاریخ شروع آزمایشی در دو جا ذخیره می‌شود تا پاک کردن یکی آن را از نو شروع نکند."""

    def __init__(self, folder: Path, settings: QSettings = None):
        self.file = folder / "state.dat"
        self.key_file = folder / "license.key"
        self.settings = settings or QSettings("clickyar", "state")
        self.device = machine_id()

    def _seal(self, data: str) -> str:
        return hmac.new(self.device.encode(), data.encode(), "sha256").hexdigest()

    def _decode(self, blob):
        if not blob:
            return None
        try:
            data, seal = blob.rsplit("|", 1)
            if hmac.compare_digest(seal, self._seal(data)):
                first, last = json.loads(data)
                return float(first), float(last)
        except (ValueError, TypeError):
            pass
        return 0.0, 0.0  # دستکاری شده: دوره‌ی آزمایشی تمام‌شده حساب می‌شود

    def _clock(self):
        """(زمان شروع، زمان فعلی)؛ عقب بردن ساعت سیستم اثری ندارد."""
        try:
            stored = self.file.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            stored = ""
        records = [r for r in map(self._decode, (stored, str(self.settings.value("t", "")))) if r]
        now = time.time()
        first = min((r[0] for r in records), default=now)
        now = max([now] + [r[1] for r in records])
        data = json.dumps([first, now])
        blob = f"{data}|{self._seal(data)}"
        self.settings.setValue("t", blob)
        self.settings.sync()
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(blob, "utf-8")
        except OSError:
            pass
        return first, now

    def status(self):
        """برمی‌گرداند (اجازه‌ی استفاده، متن وضعیت)."""
        first, now = self._clock()
        today = date.fromtimestamp(now)
        note = ""
        try:
            ok, note = verify(self.key_file.read_text("utf-8"), self.device, today)
            if ok:
                return True, note
        except (OSError, UnicodeDecodeError):
            pass
        left = TRIAL_DAYS - int((now - first) // 86400)
        if left > 0:
            return True, f"نسخه‌ی آزمایشی: {left} روز مانده"
        return False, note or "دوره‌ی آزمایشی هفت‌روزه تمام شده است"

    def activate(self, text: str):
        ok, note = verify(text, self.device, date.fromtimestamp(self._clock()[1]))
        if ok:
            self.key_file.parent.mkdir(parents=True, exist_ok=True)
            self.key_file.write_text("".join(text.split()), "utf-8")
        return ok, note


class LicenseDialog(QDialog):
    def __init__(self, license: License, parent=None):
        super().__init__(parent)
        self.license = license
        self.setWindowTitle("فعال‌سازی clickyar")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        status = QLabel(license.status()[1])
        status.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(status)
        help_text = "برای خرید لایسنس، کد دستگاه زیر را برای فروشنده بفرستید."
        if SELLER_CONTACT:
            help_text += f"\n{SELLER_CONTACT}"
        layout.addWidget(QLabel(help_text))

        row = QHBoxLayout()
        code = QLineEdit(license.device)
        code.setReadOnly(True)
        code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        copy = QPushButton("کپی کد دستگاه")
        copy.setAutoDefault(False)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(license.device))
        row.addWidget(code)
        row.addWidget(copy)
        layout.addLayout(row)

        layout.addWidget(QLabel("کد لایسنس را اینجا بچسبانید:"))
        self.key = QPlainTextEdit()
        self.key.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.key.setFixedHeight(90)
        layout.addWidget(self.key)
        self.error = QLabel()
        self.error.setStyleSheet("color: #b3261e;")
        layout.addWidget(self.error)

        buttons = QHBoxLayout()
        activate = QPushButton("فعال‌سازی")
        activate.clicked.connect(self.activate)
        close = QPushButton("بستن")
        close.clicked.connect(self.reject)
        buttons.addWidget(activate)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def activate(self):
        ok, note = self.license.activate(self.key.toPlainText())
        if ok:
            self.accept()
        else:
            self.error.setText(note)
