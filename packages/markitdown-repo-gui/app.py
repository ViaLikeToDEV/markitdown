"""MarkItDown Repo GUI. Run: python app.py"""

import html
import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

import store

STATUS = {
    "unchanged": ("เดิม", None),
    "opened": ("เปิดแก้ — ยังไม่เปลี่ยน", "#6e7781"),
    "modified": ("แก้ไขแล้ว", "#bc4c00"),
    "new": ("ใหม่", "#1a7f37"),
    "removed": ("เอาออก", "#cf222e"),
}


def column(title, *widgets):
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(4, 4, 4, 4)
    lay.addWidget(QLabel(f"<b>{title}</b>"))
    for w in widgets:
        lay.addWidget(w) if isinstance(w, QWidget) else lay.addLayout(w)
    return box


def row(*widgets):
    lay = QHBoxLayout()
    for w in widgets:
        lay.addWidget(w)
    return lay


def button(text, slot, tip=None):
    b = QPushButton(text)
    b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    return b


class Worker(QThread):
    """Runs slow work (markitdown conversion) off the UI thread so the window stays responsive."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args))
        except Exception as e:
            self.failed.emit(str(e))


def diff_html(text):
    """GitHub-style colours: + green, - red, @@ grey, file headers bold."""
    lines = []
    for line in text.splitlines():
        esc = html.escape(line) or " "
        if line.startswith(("+++ ", "--- ")):
            lines.append(f"<b>{esc}</b>")
        elif line.startswith("+"):
            lines.append(f'<span style="background-color:#dafbe1">{esc}</span>')
        elif line.startswith("-"):
            lines.append(f'<span style="background-color:#ffebe9">{esc}</span>')
        elif line.startswith("@@"):
            lines.append(f'<span style="color:#6e7781">{esc}</span>')
        else:
            lines.append(esc)
    return "<pre>" + "\n".join(lines) + "</pre>"


def diff_window(parent, title, text):
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(900, 600)
    view = QTextBrowser()
    view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    view.setHtml(diff_html(text))
    QVBoxLayout(dlg).addWidget(view)
    dlg.exec()


class VersionDialog(QDialog):
    """Pick the version with ↑/↓ per part: no typing needed."""

    def __init__(self, parent, highest):
        super().__init__(parent)
        self.setWindowTitle("บันทึกเวอร์ชันใหม่")
        self.highest = highest
        self.v = store.default_next(highest)
        big = QFont()
        big.setPointSize(22)
        big.setBold(True)
        grid = QGridLayout()
        self.ups, self.downs, self.nums = [], [], []
        for i, part in enumerate(("MAJOR", "MINOR", "PATCH")):
            up, down, num = QPushButton("▲"), QPushButton("▼"), QLabel()
            up.setToolTip(f"เพิ่ม {part}" + (" (หลักทางขวากลับเป็น 0)" if i < 2 else ""))
            down.setToolTip(f"ลด {part}")
            up.clicked.connect(lambda _, i=i: self.step(i, 1))
            down.clicked.connect(lambda _, i=i: self.step(i, -1))
            num.setFont(big)
            num.setAlignment(Qt.AlignCenter)
            col = i * 2
            grid.addWidget(QLabel(part), 0, col, Qt.AlignCenter)
            grid.addWidget(up, 1, col)
            grid.addWidget(num, 2, col)
            grid.addWidget(down, 3, col)
            if i < 2:
                dot = QLabel(".")
                dot.setFont(big)
                grid.addWidget(dot, 2, col + 1)
            self.ups.append(up)
            self.downs.append(down)
            self.nums.append(num)
        rule = (
            "เวอร์ชันแรกต้องเป็น v1.0.0"
            if highest is None
            else f"เลขสูงสุดที่เคยใช้: v{highest} — เวอร์ชันใหม่ต้องมากกว่าเสมอ"
        )
        self.note = QLineEdit()
        self.note.setPlaceholderText("หมายเหตุ (ไม่บังคับ) เช่น แก้ไขข้อ 3 ค่าเช่า")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(rule))
        lay.addLayout(grid)
        lay.addWidget(self.note)
        lay.addWidget(buttons)
        self.refresh()

    def step(self, part, delta):
        new = store.step_version(self.v, part, delta, self.highest)
        if new:
            self.v = new
            self.refresh()

    def refresh(self):
        for i in range(3):
            self.nums[i].setText(str(self.v[i]))
            self.ups[i].setEnabled(store.step_version(self.v, i, 1, self.highest) is not None)
            self.downs[i].setEnabled(store.step_version(self.v, i, -1, self.highest) is not None)

    def value(self):
        return "%d.%d.%d" % self.v


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MarkItDown Repo")
        self.resize(1250, 760)
        self.setAcceptDrops(True)
        self.worker = None  # Worker while converting
        self._draft_key = None  # last drawn draft state, to redraw only on change

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("ค้นหาในทุกเอกสาร แล้วกด Enter (Ctrl+F)")
        self.search_box.returnPressed.connect(self.search)
        self.repos = QListWidget()
        self.repos.currentItemChanged.connect(self.on_repo_changed)

        self.versions = QListWidget()
        self.versions.currentItemChanged.connect(self.show_files)
        self.files = QListWidget()
        self.files.currentItemChanged.connect(self.show_preview)

        self.preview = QTextBrowser()
        self.preview.setAcceptDrops(False)  # let drops reach the window
        self.raw = QCheckBox("แสดงข้อความดิบ")
        self.raw.toggled.connect(self.show_preview)
        self.copy_btn = button("Copy Markdown", self.copy_markdown, "Ctrl+Shift+C")
        self.word_btn = button("Open in Word", self.open_in_word,
                               "แก้ไฟล์ .docx ใน Word — แอปจับการแก้ไขเข้าร่างเวอร์ชันถัดไปให้เอง")
        self.orig_btn = button("เปิดต้นฉบับ", self.open_original, "เปิดแบบอ่านอย่างเดียว")
        self.folder_btn = button("เปิดโฟลเดอร์", self.open_folder)

        self.draft_label = QLabel()
        self.draft_list = QListWidget()
        self.draft_list.setMaximumHeight(150)
        self.draft_list.itemActivated.connect(self.open_draft_item)
        self.commit_btn = button("บันทึกเวอร์ชันใหม่ (Ctrl+S)", self.commit)

        split = QSplitter()
        split.addWidget(column(
            "Repo", self.search_box, self.repos,
            row(button("สร้าง Repo ใหม่", self.new_repo), button("เปลี่ยนชื่อ", self.rename_repo),
                button("ลบ Repo", self.delete_repo)),
        ))
        split.addWidget(column(
            "เวอร์ชัน", self.versions,
            row(button("เทียบกับ…", self.compare), button("Export ZIP", self.export),
                button("ลบเวอร์ชัน", self.delete_version)),
            QLabel("<b>ไฟล์ในเวอร์ชัน</b>"), self.files,
        ))
        split.addWidget(column(
            "ตัวอย่าง Markdown", self.preview,
            row(self.raw, self.copy_btn, self.word_btn, self.orig_btn, self.folder_btn),
        ))
        split.setSizes([250, 320, 680])
        self.split = split

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(split, 1)
        lay.addWidget(self.draft_label)
        lay.addWidget(self.draft_list)
        lay.addLayout(row(
            button("เอาออก / คืนค่า", self.toggle_draft,
                   "ไฟล์เดิม: ไม่เอาเข้าเวอร์ชันถัดไป · ไฟล์ที่แก้/ใหม่: ทิ้งจากร่าง · ไฟล์ที่เอาออก: คืนกลับ"),
            button("ดู diff ร่าง", self.show_draft_diff),
            button("Copy prompt ให้ AI ตรวจ", self.copy_ai_prompt,
                   "คัดลอกคำขอให้ AI ตรวจว่าขาดตกอะไร พร้อม diff — วางใน Claude / ChatGPT"),
            self.commit_btn,
        ))
        self.setCentralWidget(central)

        self.overlay = QLabel(central)  # drag highlight
        self.overlay.setAlignment(Qt.AlignCenter)
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.overlay.hide()

        QShortcut(QKeySequence("Ctrl+S"), self, self.commit)
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: (self.search_box.setFocus(), self.search_box.selectAll()))
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, self.copy_markdown)

        self.settings = QSettings("MarkItDownRepo", "gui")
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
            self.split.restoreState(self.settings.value("split"))
        self.load_repos(select=self.settings.value("repo"))

        self.timer = QTimer(self)  # picks up saves made in Word
        self.timer.timeout.connect(self.refresh_draft)
        self.timer.start(2000)
        self.show_preview()
        self.refresh_draft(force=True)

    # ---- helpers
    def repo_id(self):
        item = self.repos.currentItem()
        return item.data(Qt.UserRole) if item else None

    def version(self):
        item = self.versions.currentItem()
        return item.data(Qt.UserRole)["version"] if item else None

    def file_name(self):
        item = self.files.currentItem()
        return item.text() if item and self.version() else None

    def error(self, msg):
        QMessageBox.warning(self, "ผิดพลาด", str(msg))

    def tell(self, msg):
        self.statusBar().showMessage(msg, 8000)

    def busy(self):
        """True (and tells the user) while a conversion runs: other repo writes would race it."""
        if self.worker:
            self.error("กำลังแปลงไฟล์อยู่ รอให้เสร็จก่อน")
        return bool(self.worker)

    def run_task(self, what, fn, args, on_done):
        if self.busy():
            return
        self.worker = Worker(fn, *args)

        def finish():
            self.worker.wait()
            self.worker = None
            self.commit_btn.setEnabled(True)
            QApplication.restoreOverrideCursor()

        self.worker.done.connect(lambda result: (finish(), on_done(result)))
        self.worker.failed.connect(lambda msg: (finish(), self.error(f"{what}ไม่สำเร็จ:\n{msg}")))
        self.commit_btn.setEnabled(False)
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.tell(f"กำลัง{what}…")
        self.worker.start()

    def start_file(self, path):
        try:
            os.startfile(path)
        except OSError as e:
            self.error(f"เปิดไฟล์ไม่ได้ (เครื่องนี้มีโปรแกรมสำหรับไฟล์ชนิดนี้หรือไม่?):\n{e}")
            return False
        return True

    def load_repos(self, select=None):
        self.repos.clear()
        for rid, meta in store.list_repos():
            item = QListWidgetItem(meta["name"])
            item.setData(Qt.UserRole, rid)
            self.repos.addItem(item)
            if rid == select:
                self.repos.setCurrentItem(item)

    def on_repo_changed(self, *_):
        self.show_versions()
        self.refresh_draft(force=True)

    # ---- repos
    def new_repo(self):
        name, ok = QInputDialog.getText(self, "สร้าง Repo ใหม่", "ชื่อเอกสาร (Repo):")
        if ok:
            try:
                self.load_repos(select=store.create_repo(name))
            except ValueError as e:
                self.error(e)

    def rename_repo(self):
        rid = self.repo_id()
        if not rid or self.busy():
            return
        old = store.load_repo(rid)["name"]
        name, ok = QInputDialog.getText(self, "เปลี่ยนชื่อ Repo", "ชื่อใหม่:", text=old)
        if ok:
            try:
                store.rename_repo(rid, name)
                self.load_repos(select=rid)
            except ValueError as e:
                self.error(e)

    def delete_repo(self):
        rid = self.repo_id()
        if not rid or self.busy():
            return
        meta = store.load_repo(rid)
        typed, ok = QInputDialog.getText(
            self, "ลบ Repo",
            f"การลบ Repo \"{meta['name']}\" จะลบทุกเวอร์ชัน ({len(meta['versions'])}) "
            "ร่างที่ยังไม่บันทึก และไฟล์ทั้งหมดถาวร กู้คืนไม่ได้\n\nพิมพ์ชื่อ Repo เพื่อยืนยัน:",
        )
        if not ok:
            return
        if typed.strip() != meta["name"]:
            return self.error("ชื่อไม่ตรง — ยกเลิกการลบ")
        try:
            store.delete_repo(rid)
        except OSError as e:
            return self.error(f"ลบไม่สำเร็จ (มีไฟล์เปิดอยู่ใน Word หรือไม่?):\n{e}")
        self.load_repos()
        self.refresh_draft(force=True)

    # ---- versions
    def delete_version(self):
        rid, ver = self.repo_id(), self.version()
        if not ver or self.busy():
            return
        answer = QMessageBox.question(
            self, "ลบเวอร์ชัน",
            f"ลบ v{ver} และไฟล์ทั้งหมดในเวอร์ชันนี้ถาวร กู้คืนไม่ได้\n"
            f"เลขเวอร์ชันนี้จะใช้ซ้ำไม่ได้ (เวอร์ชันถัดไปต้องมากกว่า "
            f"v{store.highest_version(store.load_repo(rid))} เสมอ)\n\nยืนยัน?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            store.delete_version(rid, ver)
            self.show_versions()
            self.refresh_draft(force=True)

    def compare(self):
        rid, ver = self.repo_id(), self.version()
        if not ver:
            return
        others = [v["version"] for v in store.load_repo(rid)["versions"] if v["version"] != ver]
        if not others:
            return self.error("ต้องมีอย่างน้อย 2 เวอร์ชันจึงจะเทียบได้")
        other, ok = QInputDialog.getItem(
            self, "เทียบเวอร์ชัน", f"เทียบ v{ver} กับ:", [f"v{o}" for o in reversed(others)], 0, False
        )
        if not ok:
            return
        old, new = sorted([ver, other[1:]], key=store.parse_version)
        diff_window(self, f"ความแตกต่าง v{old} → v{new}", store.diff_versions(rid, old, new))

    def export(self):
        rid, ver = self.repo_id(), self.version()
        if not ver:
            return
        name = f"{store.load_repo(rid)['name']}_v{ver}.zip"
        dest, _ = QFileDialog.getSaveFileName(self, "Export ZIP", str(Path.home() / name), "ZIP (*.zip)")
        if dest:
            path = store.export_version(rid, ver, dest)
            QMessageBox.information(self, "สำเร็จ", f"Export แล้ว:\n{path}")

    # ---- search
    def search(self):
        hits = store.search(self.search_box.text())
        if not hits:
            return QMessageBox.information(self, "ค้นหา", "ไม่พบผลลัพธ์")
        dlg = QDialog(self)
        dlg.setWindowTitle(f"ผลการค้นหา ({len(hits)})")
        dlg.resize(700, 400)
        results = QListWidget()
        for h in hits:
            item = QListWidgetItem(f"{h['repo']} / v{h['version']} / {h['file']}    {h['snippet']}")
            item.setData(Qt.UserRole, h)
            results.addItem(item)
        results.itemActivated.connect(lambda it: (self.select_hit(it.data(Qt.UserRole)), dlg.accept()))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("ดับเบิลคลิกเพื่อเปิด"))
        lay.addWidget(results)
        dlg.exec()

    def select_hit(self, h):
        for lst, want, key in (
            (self.repos, h["repo_id"], None),
            (self.versions, h["version"], "version"),
            (self.files, h["md"], None),
        ):
            for i in range(lst.count()):
                data = lst.item(i).data(Qt.UserRole)
                if (data[key] if key else data) == want:
                    lst.setCurrentRow(i)
                    break

    # ---- browsing
    def show_versions(self, *_):
        self.versions.clear()
        rid = self.repo_id()
        if not rid:
            return
        for v in reversed(store.load_repo(rid)["versions"]):
            text = f"v{v['version']}  ({v['created']})" + (f" — {v['note']}" if v["note"] else "")
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, v)
            self.versions.addItem(item)
        if self.versions.count():
            self.versions.setCurrentRow(0)

    def show_files(self, *_):
        self.files.clear()
        item = self.versions.currentItem()
        if not item:
            return
        for f in item.data(Qt.UserRole)["files"]:
            fi = QListWidgetItem(f["name"])
            fi.setData(Qt.UserRole, f["md"])
            self.files.addItem(fi)
        if self.files.count():
            self.files.setCurrentRow(0)

    def show_preview(self, *_):
        name = self.file_name()
        for b in (self.copy_btn, self.orig_btn, self.folder_btn):
            b.setEnabled(bool(name))
        self.word_btn.setEnabled(bool(name) and name.lower().endswith(".docx"))
        if not (name and self.repo_id()):  # lists fire this mid-clear
            self.preview.clear()
            return
        text = self.current_markdown()
        self.preview.setPlainText(text) if self.raw.isChecked() else self.preview.setMarkdown(text)

    def current_markdown(self):
        md = self.files.currentItem().data(Qt.UserRole)
        return store.markdown_path(self.repo_id(), self.version(), md).read_text(encoding="utf-8")

    # ---- preview actions
    def copy_markdown(self):
        if not (self.file_name() and self.repo_id()):
            return
        QApplication.clipboard().setText(self.current_markdown())
        self.tell(f"คัดลอก Markdown ของ {self.file_name()} แล้ว")

    def open_in_word(self):
        rid, name = self.repo_id(), self.file_name()
        if not name or self.busy():
            return
        try:
            path = store.draft_edit(rid, name)
        except (ValueError, OSError) as e:
            return self.error(e)
        if self.start_file(path):
            latest = store.latest_version(store.load_repo(rid))
            self.tell(f"เปิด {name} (จาก v{latest}) ใน Word แล้ว — แก้แล้วกด Save ใน Word แอปจะจับการแก้ไขเข้าร่างให้เอง")
        self.refresh_draft(force=True)

    def open_original(self):
        if self.file_name():
            self.start_file(store.version_dir(self.repo_id(), self.version()) / "original" / self.file_name())

    def open_folder(self):
        if self.version():
            self.start_file(store.version_dir(self.repo_id(), self.version()))

    # ---- draft of the next version
    def refresh_draft(self, force=False):
        if self.worker and not force:
            return
        rid = self.repo_id()
        if not rid:
            self._draft_key = None
            self.draft_list.clear()
            self.draft_label.setText("เลือกหรือสร้าง Repo แล้วลากไฟล์มาวางที่หน้าต่างนี้")
            return
        files = store.draft_files(rid)
        word_open = store.draft_word_open(rid)
        key = (rid, word_open, tuple((f["name"], f["status"]) for f in files))
        if key == self._draft_key and not force:
            return
        self._draft_key = key
        self.draft_list.clear()
        for f in files:
            label, colour = STATUS[f["status"]]
            item = QListWidgetItem(f"[{label}]  {f['name']}")
            item.setData(Qt.UserRole, f)
            if colour:
                item.setForeground(QBrush(QColor(colour)))
            if f["status"] == "removed":
                font = item.font()
                font.setStrikeOut(True)
                item.setFont(font)
            self.draft_list.addItem(item)
        latest = store.latest_version(store.load_repo(rid))
        changes = sum(f["status"] in ("new", "modified", "removed") for f in files)
        text = f"<b>ร่างเวอร์ชันถัดไป</b> (ฐาน: {'v' + latest if latest else 'ยังไม่มีเวอร์ชัน'}) — "
        text += f"{changes} การเปลี่ยนแปลง" if changes else "ยังไม่มีการเปลี่ยนแปลง · ลากไฟล์มาวาง หรือ Open in Word"
        if word_open:
            text += ' · <span style="color:#bc4c00">Word เปิดไฟล์ในร่างอยู่</span>'
        self.draft_label.setText(text)

    def selected_draft(self):
        item = self.draft_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def open_draft_item(self, item):
        f = item.data(Qt.UserRole)
        if f["status"] == "unchanged" and f["name"].lower().endswith(".docx"):
            return self.open_draft_docx(f["name"])
        self.start_file(f["path"])

    def open_draft_docx(self, name):
        try:
            self.start_file(store.draft_edit(self.repo_id(), name))
        except (ValueError, OSError) as e:
            self.error(e)
        self.refresh_draft(force=True)

    def toggle_draft(self):
        f = self.selected_draft()
        if not f or self.busy():
            return
        if f["status"] in ("modified", "new"):
            answer = QMessageBox.question(
                self, "ทิ้งจากร่าง",
                f"ทิ้ง {f['name']} ({STATUS[f['status']][0]}) ออกจากร่าง? การแก้ไขในไฟล์นี้จะหายไป",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        try:
            store.draft_toggle(self.repo_id(), f["name"])
        except OSError:
            return self.error(f"{f['name']} ยังเปิดอยู่ใน Word — ปิดไฟล์ก่อน")
        self.refresh_draft(force=True)

    def show_draft_diff(self):
        rid = self.repo_id()
        if rid:
            self.run_task("แปลงไฟล์ในร่างเพื่อเทียบ", store.diff_draft, (rid,),
                          lambda text: diff_window(self, "ร่าง เทียบกับเวอร์ชันล่าสุด", text))

    def copy_ai_prompt(self):
        rid = self.repo_id()
        if not rid:
            return

        def copied(text):
            QApplication.clipboard().setText(text)
            QMessageBox.information(
                self, "คัดลอกแล้ว",
                f"คัดลอก prompt ให้ AI ตรวจแล้ว ({len(text):,} ตัวอักษร)\n"
                "วางใน Claude หรือ ChatGPT ได้เลย แล้วถามต่อเรื่องส่วนที่แก้ไขได้",
            )

        self.run_task("เตรียม prompt", store.review_prompt, (rid,), copied)

    # ---- drag & drop with confirmation
    def dragEnterEvent(self, e):
        if not e.mimeData().hasUrls():
            return
        e.acceptProposedAction()
        rid = self.repo_id()
        colour = "rgba(9,105,218,60)" if rid else "rgba(207,34,46,60)"
        border = "#0969da" if rid else "#cf222e"
        text = f"วางเพื่อเพิ่มเข้า Repo: {store.load_repo(rid)['name']}" if rid else "เลือก Repo ก่อน"
        self.overlay.setStyleSheet(
            f"background:{colour}; border:3px dashed {border}; font-size:22pt; font-weight:bold;"
        )
        self.overlay.setText(text)
        self.overlay.setGeometry(self.centralWidget().rect())
        self.overlay.raise_()
        self.overlay.show()

    def dragLeaveEvent(self, e):
        self.overlay.hide()

    def dropEvent(self, e):
        self.overlay.hide()
        if self.busy():
            return
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        paths = [p for p in paths if p.is_file()]
        if not paths:
            return self.error("ลากได้เฉพาะไฟล์ (ไม่รับโฟลเดอร์)")
        rid = self.repo_id()
        if not rid:
            return self.error("กรุณาเลือกหรือสร้าง Repo ก่อนลากไฟล์เข้า")
        status = {f["name"]: f["status"] for f in store.draft_files(rid)}
        lines = []
        for p in paths:
            s = status.get(p.name)
            tag = "ใหม่" if s in (None, "new") else "แทนที่ไฟล์เดิม"
            if s == "modified":
                tag = "ทับไฟล์ที่แก้ไว้ในร่าง — การแก้ไขนั้นจะหาย"
            lines.append(f"• {p.name}  ({tag})")
        repo_name = store.load_repo(rid)["name"]
        answer = QMessageBox.question(
            self, "ยืนยันการเพิ่มไฟล์",
            f"ยืนยันเพิ่มไฟล์เหล่านี้เข้าร่างเวอร์ชันถัดไปของ Repo \"{repo_name}\"?\n\n" + "\n".join(lines),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            store.draft_add(rid, paths)
        except (ValueError, OSError) as e:
            return self.error(e)
        self.refresh_draft(force=True)

    # ---- commit
    def commit(self):
        rid = self.repo_id()
        if not rid or self.busy():
            return
        if not store.draft_has_changes(rid):
            return self.error("ร่างยังไม่มีการเปลี่ยนแปลง — ลากไฟล์มาวาง หรือใช้ Open in Word ก่อน")
        if store.draft_word_open(rid):
            answer = QMessageBox.question(
                self, "Word ยังเปิดอยู่",
                "Word ยังเปิดไฟล์ในร่างอยู่ — กด Save ใน Word แล้วหรือยัง?\n"
                "ถ้ายังไม่ Save การแก้ไขล่าสุดจะไม่อยู่ในเวอร์ชันนี้\n\nบันทึกเวอร์ชันต่อเลย?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        dlg = VersionDialog(self, store.highest_version(store.load_repo(rid)))
        if dlg.exec() != QDialog.Accepted:
            return

        def done(vname):
            self.load_repos(select=rid)
            self.refresh_draft(force=True)
            QMessageBox.information(self, "สำเร็จ", f"บันทึก {vname} แล้ว")

        self.run_task("แปลงและบันทึกเวอร์ชัน", store.commit_draft,
                      (rid, dlg.value(), dlg.note.text()), done)

    def closeEvent(self, e):
        if self.worker:
            e.ignore()  # closing mid-save would leave a temp folder behind
            return self.error("กำลังแปลงไฟล์อยู่ รอให้เสร็จก่อนปิดโปรแกรม")
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("split", self.split.saveState())
        self.settings.setValue("repo", self.repo_id())


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
