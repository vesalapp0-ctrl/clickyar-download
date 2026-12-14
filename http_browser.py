"""clickyar: مرورگر ساده با تب و صفحه‌ی اصلی، برای سایت‌هایی که فقط HTTP دارند."""
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QPushButton, QStackedWidget, QTabWidget, QToolBar, QToolButton, QVBoxLayout,
    QWidget,
)

from license import License, LicenseDialog
from protect import Blocker, Updater


def to_url(text: str) -> QUrl:
    """اگر پروتکل نوشته نشده باشد، http:// اضافه می‌شود."""
    text = text.strip()
    if "://" not in text:
        text = "http://" + text
    return QUrl(text)


def resource(name: str) -> str:
    """مسیر فایل همراه برنامه، چه در حالت نصب‌شده و چه در حالت عادی."""
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name)


def harden(profile: QWebEngineProfile):
    """تنظیمات سخت‌گیرانه‌ی امنیت و حریم خصوصی."""
    settings = profile.settings()
    attribute = QWebEngineSettings.WebAttribute
    for name, value in (
        (attribute.PluginsEnabled, False),
        (attribute.JavascriptCanOpenWindows, False),
        (attribute.JavascriptCanAccessClipboard, False),
        (attribute.AllowRunningInsecureContent, False),
        (attribute.LocalContentCanAccessRemoteUrls, False),
        (attribute.DnsPrefetchEnabled, False),
        (attribute.WebRTCPublicInterfacesOnly, True),
    ):
        settings.setAttribute(name, value)
    # کوکی سایت‌های شخص ثالث (ردیاب‌ها) پذیرفته نمی‌شود
    profile.cookieStore().setCookieFilter(lambda request: not request.thirdParty)


class Favorites:
    """سایت‌های اصلی؛ در پوشه‌ی تنظیمات کاربر ذخیره می‌شوند."""

    def __init__(self):
        folder = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )
        self.path = Path(folder) / "favorites.json"
        self.items = []
        source = self.path
        # سایت‌های ذخیره‌شده در نسخه‌ی قبلی (HttpBrowser) منتقل می‌شوند
        old = Path(folder).parent / "HttpBrowser" / "favorites.json"
        if not source.exists() and old.exists():
            source = old
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            self.items = [{"name": str(i["name"]), "url": str(i["url"])} for i in data]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            # فایل خراب کنار گذاشته می‌شود تا رونویسی نشود
            try:
                source.replace(source.with_suffix(".bad"))
            except OSError:
                pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)


class SiteDialog(QDialog):
    def __init__(self, parent, title, name="", url=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        layout = QFormLayout(self)
        self.name = QLineEdit(name)
        self.url = QLineEdit(url)
        self.url.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.url.setPlaceholderText("example.com")
        layout.addRow("نام سایت:", self.name)
        layout.addRow("آدرس:", self.url)
        buttons = QDialogButtonBox()
        buttons.addButton("ذخیره", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("انصراف", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self):
        url = self.url.text().strip()
        return {"name": self.name.text().strip() or url, "url": url}


class HomePage(QWidget):
    def __init__(self, browser, open_url):
        super().__init__()
        self.browser = browser
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 30, 40, 30)

        title = QLabel("سایت‌های اصلی")
        title.setStyleSheet("font-size: 22px; font-weight: bold;")
        layout.addWidget(title)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSpacing(8)
        self.list.setWordWrap(True)
        self.list.setStyleSheet(
            "QListWidget { border: none; background: transparent; }"
            "QListWidget::item { border: 1px solid #b8c4d0; border-radius: 10px;"
            " background: #eef3f8; color: #14212e; font-size: 15px; }"
            "QListWidget::item:selected { background: #cfe0f5; border-color: #2f6fb5; }"
        )
        self.list.itemActivated.connect(
            lambda item: open_url(item.data(Qt.ItemDataRole.UserRole))
        )
        self.list.itemClicked.connect(self.list.setCurrentItem)
        layout.addWidget(self.list)

        hint = QLabel("برای باز کردن هر سایت روی آن دوبار کلیک کنید.")
        layout.addWidget(hint)

        row = QHBoxLayout()
        for text, slot in (
            ("افزودن سایت", self.add),
            ("ویرایش", self.edit),
            ("حذف", self.remove),
        ):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)

    def refresh(self):
        self.list.clear()
        for site in self.browser.favorites.items:
            item = QListWidgetItem(site["name"])
            item.setData(Qt.ItemDataRole.UserRole, site["url"])
            item.setToolTip(site["url"])
            item.setSizeHint(QSize(170, 80))
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list.addItem(item)

    def add(self, checked=False, name="", url=""):
        dialog = SiteDialog(self, "افزودن سایت", name, url)
        if dialog.exec() and dialog.values()["url"]:
            self.browser.favorites.items.append(dialog.values())
            self.browser.favorites_changed()

    def edit(self):
        row = self.list.currentRow()
        if row < 0:
            return
        site = self.browser.favorites.items[row]
        dialog = SiteDialog(self, "ویرایش سایت", site["name"], site["url"])
        if dialog.exec() and dialog.values()["url"]:
            self.browser.favorites.items[row] = dialog.values()
            self.browser.favorites_changed()

    def remove(self):
        row = self.list.currentRow()
        if row < 0:
            return
        box = QMessageBox(self)
        box.setWindowTitle("حذف سایت")
        box.setText(f"«{self.browser.favorites.items[row]['name']}» حذف شود؟")
        yes = box.addButton("حذف", QMessageBox.ButtonRole.YesRole)
        box.addButton("انصراف", QMessageBox.ButtonRole.NoRole)
        box.exec()
        if box.clickedButton() == yes:
            del self.browser.favorites.items[row]
            self.browser.favorites_changed()


class WebView(QWebEngineView):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser

    def createWindow(self, window_type):
        # لینک‌هایی که پنجره‌ی جدید می‌خواهند در تب جدید باز می‌شوند
        return self.browser.new_tab().show_view()


class Tab(QStackedWidget):
    """هر تب یا صفحه‌ی اصلی را نشان می‌دهد یا سایت را."""

    def __init__(self, browser):
        super().__init__()
        self.browser = browser
        self.view = None
        self.home = HomePage(browser, self.open)
        self.home.refresh()
        self.addWidget(self.home)

    def show_view(self):
        if self.view is None:
            self.view = WebView(self.browser)
            self.addWidget(self.view)
            self.view.urlChanged.connect(lambda _: self.browser.update_ui(self))
            self.view.titleChanged.connect(lambda _: self.browser.update_ui(self))
            self.view.loadStarted.connect(
                lambda: self.browser.statusBar().showMessage("در حال بارگذاری...")
            )
            self.view.loadFinished.connect(
                lambda ok: self.browser.statusBar().showMessage(
                    "آماده" if ok else "اتصال برقرار نشد", 5000
                )
            )
        self.setCurrentWidget(self.view)
        self.browser.update_ui(self)
        return self.view

    def open(self, text):
        url = to_url(text)
        # file: و javascript: و data: از نوار آدرس باز نمی‌شوند
        if url.scheme() not in ("http", "https"):
            self.browser.statusBar().showMessage("این نوع آدرس مجاز نیست", 5000)
            return
        self.show_view().load(url)

    def go_home(self):
        self.setCurrentWidget(self.home)
        self.browser.update_ui(self)

    def showing_site(self):
        return self.view is not None and self.currentWidget() is self.view


class Browser(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1100, 750)
        self.favorites = Favorites()

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        plus = QToolButton()
        plus.setText("+")
        plus.setToolTip("تب جدید (Ctrl+T)")
        plus.clicked.connect(lambda: self.new_tab())
        self.tabs.setCornerWidget(plus)
        self.setCentralWidget(self.tabs)

        bar = QToolBar()
        bar.setMovable(False)
        self.addToolBar(bar)
        for title, slot, key in (
            ("قبلی", self.back, "Alt+Left"),
            ("بعدی", self.forward, "Alt+Right"),
            ("بارگذاری مجدد", self.reload, "F5"),
            ("خانه", lambda: self.current().go_home(), "Alt+Home"),
        ):
            action = QAction(title, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(slot)
            bar.addAction(action)

        self.address = QLineEdit()
        self.address.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.address.setPlaceholderText("example.com")
        self.address.returnPressed.connect(self.go)
        bar.addWidget(self.address)

        star = QAction("☆ افزودن به صفحه اصلی", self)
        star.setShortcut(QKeySequence("Ctrl+D"))
        star.triggered.connect(self.add_current)
        bar.addAction(star)

        for key, slot in (
            ("Ctrl+T", lambda: self.new_tab()),
            ("Ctrl+W", lambda: self.close_tab(self.tabs.currentIndex())),
            ("Ctrl+L", self.focus_address),
        ):
            action = QAction(self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(slot)
            self.addAction(action)

        self.license = License(self.favorites.path.parent)
        license_action = QAction("لایسنس", self)
        license_action.triggered.connect(self.show_license)
        bar.addAction(license_action)
        self.license_label = QLabel()
        self.statusBar().addPermanentWidget(self.license_label)

        self.security = QLabel()
        self.statusBar().addPermanentWidget(self.security)
        self.shield = QLabel()
        self.statusBar().addPermanentWidget(self.shield)

        self.blocker = Blocker(self.favorites.path.parent / "lists", self)
        QWebEngineProfile.defaultProfile().setUrlRequestInterceptor(self.blocker)
        queued = Qt.ConnectionType.QueuedConnection
        self.blocker.blocked.connect(self.on_blocked, queued)
        self.blocker.changed.connect(self.show_shield, queued)
        self.show_shield(self.blocker.count())

        try:
            version = Path(resource("version.txt")).read_text("utf-8-sig").strip()
        except OSError:
            version = ""  # اجرای مستقیم از سورس؛ به‌روزرسانی ندارد
        self.updater = Updater(version, self)
        self.updater.available.connect(self.offer_update, queued)
        self.updater.ready.connect(self.install_update, queued)
        self.updater.failed.connect(
            lambda e: QMessageBox.warning(self, "به‌روزرسانی", f"دانلود انجام نشد:\n{e}"), queued
        )
        self.declined = None
        self.tabs.currentChanged.connect(lambda _: self.update_ui(self.current()))
        self.new_tab()

    def start_protection(self):
        """دریافت فهرست‌ها و بررسی نسخه‌ی جدید؛ هر چند ساعت تکرار می‌شود."""
        def run():
            self.blocker.update_async()
            self.updater.check_async()
        self.timer = QTimer(self)
        self.timer.timeout.connect(run)
        self.timer.start(6 * 3600 * 1000)
        run()

    def check_license(self) -> bool:
        """اگر آزمایشی تمام شده و لایسنس وارد نشود، False برمی‌گرداند."""
        ok, note = self.license.status()
        if not ok:
            if not LicenseDialog(self.license, self).exec():
                return False
            ok, note = self.license.status()
        self.license_label.setText(note)
        return ok

    def show_license(self):
        LicenseDialog(self.license, self).exec()
        self.license_label.setText(self.license.status()[1])

    def watch_license(self):
        """اگر مدت وسط کار تمام شود، برنامه قفل می‌شود."""
        self.license_timer = QTimer(self)

        def check():
            self.license_timer.stop()
            if self.check_license():
                self.license_timer.start(15 * 60 * 1000)
            else:
                QApplication.quit()

        self.license_timer.timeout.connect(check)
        self.license_timer.start(15 * 60 * 1000)

    def show_shield(self, count):
        self.shield.setText(
            f"🛡 محافظت فعال: {count:,} دامنه" if count else "⚠ فهرست محافظت هنوز دریافت نشده"
        )

    def on_blocked(self, reason, host, page):
        self.statusBar().showMessage(f"مسدود شد ({reason}): {host}", 5000)
        if not page:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("سایت خطرناک")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"{host}\nدر فهرست سایت‌های {reason} است و مسدود شد.")
        back = box.addButton("بستن", QMessageBox.ButtonRole.RejectRole)
        anyway = box.addButton("با قبول خطر باز کن", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(back)
        box.exec()
        if box.clickedButton() == anyway:
            self.blocker.allowed.add(host.lower())
            self.current().open(page)

    def offer_update(self, release):
        if release["version"] == self.declined:
            return
        box = QMessageBox(self)
        box.setWindowTitle("به‌روزرسانی")
        box.setText(f"نسخه‌ی جدید {release['version']} آماده است. نصب شود؟")
        yes = box.addButton("دانلود و نصب", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("بعداً", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == yes:
            self.statusBar().showMessage("در حال دانلود نسخه‌ی جدید...")
            self.updater.download_async(release)
        else:
            self.declined = release["version"]

    def install_update(self, path):
        try:
            os.startfile(path)
        except OSError as error:
            QMessageBox.warning(self, "به‌روزرسانی", f"نصب اجرا نشد:\n{error}")
            return
        QApplication.quit()

    def current(self) -> Tab:
        return self.tabs.currentWidget()

    def new_tab(self) -> Tab:
        tab = Tab(self)
        self.tabs.setCurrentIndex(self.tabs.addTab(tab, "صفحه اصلی"))
        self.focus_address()
        return tab

    def close_tab(self, index):
        tab = self.tabs.widget(index)
        if self.tabs.count() == 1:
            self.new_tab()
        self.tabs.removeTab(self.tabs.indexOf(tab))
        tab.deleteLater()

    def focus_address(self):
        self.address.setFocus()
        self.address.selectAll()

    def go(self):
        if self.address.text().strip():
            self.current().open(self.address.text())

    def back(self):
        tab = self.current()
        if not tab.showing_site():
            return
        if tab.view.history().canGoBack():
            tab.view.back()
        else:
            tab.go_home()

    def forward(self):
        tab = self.current()
        if tab.showing_site():
            tab.view.forward()
        elif tab.view is not None:
            tab.show_view()

    def reload(self):
        if self.current().showing_site():
            self.current().view.reload()

    def add_current(self):
        tab = self.current()
        if tab.showing_site():
            tab.home.add(name=tab.view.title(), url=tab.view.url().toString())
        else:
            tab.home.add()

    def favorites_changed(self):
        try:
            self.favorites.save()
        except OSError as error:
            QMessageBox.warning(self, "خطا", f"ذخیره نشد:\n{error}")
        for i in range(self.tabs.count()):
            self.tabs.widget(i).home.refresh()

    def update_ui(self, tab):
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        site = tab.showing_site()
        title = (tab.view.title() or tab.view.url().host()) if site else "صفحه اصلی"
        short = title if len(title) <= 25 else title[:24] + "…"
        self.tabs.setTabText(index, short.replace("&", "&&"))
        self.tabs.setTabToolTip(index, title)
        if tab is not self.current():
            return
        self.setWindowTitle(f"{title} - clickyar")
        scheme = tab.view.url().scheme() if site else ""
        self.address.setText(tab.view.url().toString() if site else "")
        if scheme == "http":
            self.security.setText("⚠ اتصال رمزنگاری نشده؛ رمز و اطلاعات بانکی وارد نکنید")
        elif scheme == "https":
            self.security.setText("اتصال امن")
        else:
            self.security.clear()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("clickyar")
    app.setWindowIcon(QIcon(resource("clickyar.ico")))
    harden(QWebEngineProfile.defaultProfile())
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    window = Browser()
    window.show()
    if not window.check_license():
        sys.exit(0)
    window.watch_license()
    window.start_protection()
    if len(sys.argv) > 1:
        window.current().open(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
