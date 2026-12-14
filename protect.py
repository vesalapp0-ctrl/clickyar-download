"""مسدودسازی سایت‌های خطرناک و ردیاب‌ها، و به‌روزرسانی خودکار برنامه."""
import hashlib
import json
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor

REPO = "vesalapp0-ctrl/clickyar-download"
SETUP_NAME = "clickyarSetup.exe"

# برای هر فهرست، آدرس‌های جایگزین به ترتیب امتحان می‌شوند
LISTS = {
    "phishing": (
        "https://malware-filter.gitlab.io/malware-filter/phishing-filter-hosts.txt",
        "https://phishing-filter.pages.dev/phishing-filter-hosts.txt",
    ),
    "malware": (
        "https://malware-filter.gitlab.io/malware-filter/urlhaus-filter-hosts.txt",
        "https://urlhaus-filter.pages.dev/urlhaus-filter-hosts.txt",
    ),
    "trackers": (
        "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts",
    ),
}


def fetch(url: str, limit: int = 30_000_000) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "clickyar"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file too large")
    return data


def parse_hosts(text: str) -> set:
    hosts = set()
    for line in text.splitlines():
        parts = line.split("#")[0].split()
        if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1"):
            host = parts[1].lower().rstrip(".")
            if "." in host and host not in ("0.0.0.0", "127.0.0.1", "localhost.localdomain"):
                hosts.add(host)
    return hosts


def site(host: str) -> str:
    return ".".join(host.split(".")[-2:])


class Blocker(QWebEngineUrlRequestInterceptor):
    blocked = Signal(str, str, str)  # نوع، دامنه، آدرس صفحه (خالی اگر جزء صفحه باشد)
    changed = Signal(int)  # تعداد دامنه‌های فعال

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.lists = {name: set() for name in LISTS}
        self.allowed = set()  # دامنه‌هایی که کاربر در این اجرا مجاز کرده
        for name in LISTS:
            try:
                self.lists[name] = parse_hosts(self.cache(name).read_text("utf-8", "ignore"))
            except OSError:
                pass

    def cache(self, name):
        return self.folder / f"{name}.txt"

    def count(self):
        return sum(len(s) for s in self.lists.values())

    def update_async(self):
        threading.Thread(target=self.update, daemon=True).start()

    def update(self, max_age=12 * 3600):
        for name, urls in LISTS.items():
            path = self.cache(name)
            if self.lists[name] and path.exists() and time.time() - path.stat().st_mtime < max_age:
                continue
            for url in urls:
                try:
                    text = fetch(url).decode("utf-8", "ignore")
                    hosts = parse_hosts(text)
                    if not hosts:
                        continue
                    self.folder.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, "utf-8")
                    self.lists[name] = hosts
                    break
                except (OSError, ValueError):
                    continue
        self.changed.emit(self.count())

    def reason(self, host: str, first_party: str, main_frame: bool):
        host = host.lower().rstrip(".")
        if host in self.allowed:
            return None
        if host in self.lists["phishing"]:
            return "فیشینگ"
        if host in self.lists["malware"]:
            return "بدافزار"
        # ردیاب‌ها فقط وقتی داخل سایت دیگری بارگذاری شوند مسدود می‌شوند
        if not main_frame and host in self.lists["trackers"] and site(host) != site(first_party):
            return "ردیاب"
        return None

    def interceptRequest(self, info):
        url = info.requestUrl()
        main_frame = info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        reason = self.reason(url.host(), info.firstPartyUrl().host(), main_frame)
        if reason:
            info.block(True)
            self.blocked.emit(reason, url.host(), url.toString() if main_frame else "")


def version_tuple(text: str):
    return tuple(int(p) for p in text.strip().lstrip("v").split("."))


class Updater(QObject):
    available = Signal(dict)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.current = current

    def check_async(self):
        if self.current:
            threading.Thread(target=self.check, daemon=True).start()

    def check(self):
        try:
            data = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 2_000_000))
            if version_tuple(data["tag_name"]) <= version_tuple(self.current):
                return
            asset = next(a for a in data["assets"] if a["name"] == SETUP_NAME)
            self.available.emit({"version": data["tag_name"], "url": asset["browser_download_url"],
                                 "digest": asset.get("digest") or ""})
        except (OSError, ValueError, KeyError, StopIteration):
            pass  # بدون اینترنت، دفعه‌ی بعد دوباره بررسی می‌شود

    def download_async(self, release):
        threading.Thread(target=self.download, args=(release,), daemon=True).start()

    def download(self, release):
        try:
            data = fetch(release["url"], 400_000_000)
            # فایل فقط وقتی اجرا می‌شود که با اثر انگشت اعلام‌شده در گیت‌هاب یکی باشد
            if release["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
                raise ValueError("checksum mismatch")
            path = Path(tempfile.mkdtemp(prefix="clickyar-")) / SETUP_NAME
            path.write_bytes(data)
            self.ready.emit(str(path))
        except (OSError, ValueError) as error:
            self.failed.emit(str(error))
