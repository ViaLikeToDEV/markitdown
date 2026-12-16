"""MarkItDown Repo GUI. Run: python app.py"""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTextBrowser,
    QVBoxLayout, QWidget,
)

import store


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


class CommitWorker(QThread):
    """Runs the conversion off the UI thread so the window stays responsive."""

    done = Signal(str)
    failed = Signal(str)

    def __init__(self, repo_id, version, note, paths):
        super().__init__()
        self.args = (repo_id, version, note, list(paths))

    def run(self):
        try:
            self.done.emit(store.commit_version(*self.args))
        except Exception as e:
            self.failed.emit(str(e))


def text_window(parent, title, text):
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(900, 600)
    view = QPlainTextEdit(text)
    view.setReadOnly(True)
    view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    QVBoxLayout(dlg).addWidget(view)
    dlg.exec()


class VersionDialog(QDialog):
    def __init__(self, parent, latest):
        super().__init__(parent)
        self.setWindowTitle("บันทึกเวอร์ชันใหม่")
        self.version = QLineEdit()
        self.version.setPlaceholderText("1.0.0" if latest is None else f"มากกว่า {latest}")
        self.note = QLineEdit()
        rule = (
            "เวอร์ชันแรกต้องเป็น 1.0.0"
            if latest is None
            else f"เลขสูงสุดที่เคยใช้: v{latest} — เวอร์ชันใหม่ต้องมากกว่าเสมอ (MAJOR.MINOR.PATCH)"
        )
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.addRow(QLabel(rule))
        form.addRow("เวอร์ชัน:", self.version)
        form.addRow("หมายเหตุ:", self.note)
        form.addRow(buttons)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MarkItDown Repo")
        self.resize(1200, 700)
        self.setAcceptDrops(True)
        self.staged = []  # list[Path]
        self.staged_repo = None  # repo id the staged files belong to
        self.worker = None  # CommitWorker while a version is being saved

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("ค้นหาในทุกเอกสาร แล้วกด Enter")
        self.search_box.returnPressed.connect(self.search)
        self.repos = QListWidget()
        self.repos.currentItemChanged.connect(self.show_versions)
        new_btn = QPushButton("สร้าง Repo ใหม่")
        new_btn.clicked.connect(self.new_repo)
        rename_btn = QPushButton("เปลี่ยนชื่อ")
        rename_btn.clicked.connect(self.rename_repo)
        del_repo_btn = QPushButton("ลบ Repo")
        del_repo_btn.clicked.connect(self.delete_repo)

        self.versions = QListWidget()
        self.versions.currentItemChanged.connect(self.show_files)
        diff_btn = QPushButton("เทียบกับ…")
        diff_btn.clicked.connect(self.compare)
        export_btn = QPushButton("Export ZIP")
        export_btn.clicked.connect(self.export)
        del_ver_btn = QPushButton("ลบเวอร์ชัน")
        del_ver_btn.clicked.connect(self.delete_version)
        self.files = QListWidget()
        self.files.currentItemChanged.connect(self.show_preview)

        self.preview = QTextBrowser()
        self.preview.setAcceptDrops(False)  # let drops reach the window
        self.raw = QCheckBox("แสดงข้อความดิบ")
        self.raw.toggled.connect(self.show_preview)

        self.staged_label = QLabel()
        self.staged_list = QListWidget()
        self.staged_list.setMaximumHeight(120)
        remove_btn = QPushButton("เอาไฟล์ที่เลือกออก")
        remove_btn.clicked.connect(self.remove_staged)
        self.commit_btn = QPushButton("บันทึกเวอร์ชันใหม่")
        self.commit_btn.clicked.connect(self.commit)

        split = QSplitter()
        split.addWidget(
            column("Repo", self.search_box, self.repos, row(new_btn, rename_btn, del_repo_btn))
        )
        split.addWidget(
            column(
                "เวอร์ชัน", self.versions, row(diff_btn, export_btn, del_ver_btn),
                QLabel("<b>ไฟล์ในเวอร์ชัน</b>"), self.files,
            )
        )
        split.addWidget(column("ตัวอย่าง Markdown", self.preview, self.raw))
        split.setSizes([250, 300, 650])

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(split, 1)
        lay.addWidget(self.staged_label)
        lay.addWidget(self.staged_list)
        lay.addLayout(row(remove_btn, self.commit_btn))
        self.setCentralWidget(central)

        self.load_repos()
        self.refresh_staged()

    # ---- helpers
    def repo_id(self):
        item = self.repos.currentItem()
        return item.data(Qt.UserRole) if item else None

    def error(self, msg):
        QMessageBox.warning(self, "ผิดพลาด", str(msg))

    def busy(self):
        """True (and tells the user) while a save runs: other repo.json writes would race it."""
        if self.worker:
            self.error("กำลังบันทึกเวอร์ชันอยู่ รอให้เสร็จก่อน")
        return bool(self.worker)

    def load_repos(self, select=None):
        self.repos.clear()
        for rid, meta in store.list_repos():
            item = QListWidgetItem(meta["name"])
            item.setData(Qt.UserRole, rid)
            self.repos.addItem(item)
            if rid == select:
                self.repos.setCurrentItem(item)

    def refresh_staged(self):
        self.staged_list.clear()
        self.staged_list.addItems([str(p) for p in self.staged])
        if self.staged:
            name = store.load_repo(self.staged_repo)["name"]
            self.staged_label.setText(f"ไฟล์รอบันทึก ({len(self.staged)}) → Repo: <b>{name}</b>")
        else:
            self.staged_repo = None
            self.staged_label.setText("ลากไฟล์มาวางที่หน้าต่างนี้เพื่อเตรียมบันทึกเป็นเวอร์ชันใหม่")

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
                self.refresh_staged()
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
            "และไฟล์ทั้งหมดถาวร กู้คืนไม่ได้\n\nพิมพ์ชื่อ Repo เพื่อยืนยัน:",
        )
        if not ok:
            return
        if typed.strip() != meta["name"]:
            return self.error("ชื่อไม่ตรง — ยกเลิกการลบ")
        store.delete_repo(rid)
        if self.staged_repo == rid:
            self.staged = []
        self.load_repos()
        self.refresh_staged()

    # ---- versions
    def version(self):
        item = self.versions.currentItem()
        return item.data(Qt.UserRole)["version"] if item else None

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
        text_window(self, f"ความแตกต่าง v{old} → v{new}", store.diff_versions(rid, old, new))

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
        v, f = self.versions.currentItem(), self.files.currentItem()
        if not (v and f and self.repo_id()):  # lists fire this mid-clear
            self.preview.clear()
            return
        path = store.markdown_path(self.repo_id(), v.data(Qt.UserRole)["version"], f.data(Qt.UserRole))
        text = path.read_text(encoding="utf-8")
        self.preview.setPlainText(text) if self.raw.isChecked() else self.preview.setMarkdown(text)

    # ---- drag & drop with confirmation
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if self.busy():
            return
        paths =[Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        paths = [p for p in paths if p.is_file()]
        if not paths:
            return self.error("ลากได้เฉพาะไฟล์ (ไม่รับโฟลเดอร์)")
        rid = self.repo_id()
        if not rid:
            return self.error("กรุณาเลือกหรือสร้าง Repo ก่อนลากไฟล์เข้า")
        if self.staged and self.staged_repo != rid:
            return self.error("มีไฟล์รอบันทึกของ Repo อื่นอยู่ — บันทึกหรือเอาออกก่อน")
        names = [p.name for p in self.staged + paths]
        dup = {n for n in names if names.count(n) > 1}
        if dup:
            return self.error("มีไฟล์ชื่อซ้ำ: " + ", ".join(sorted(dup)))
        repo_name = store.load_repo(rid)["name"]
        listing = "\n".join(f"• {p.name}" for p in paths)
        answer = QMessageBox.question(
            self, "ยืนยันการเพิ่มไฟล์",
            f"ยืนยันเพิ่มไฟล์เหล่านี้เข้า Repo \"{repo_name}\"?\n\n{listing}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.staged += paths
            self.staged_repo = rid
            self.refresh_staged()

    def remove_staged(self):
        if self.worker:
            return
        for item in self.staged_list.selectedItems():
            self.staged.remove(Path(item.text()))
        self.refresh_staged()

    # ---- commit
    def commit(self):
        if not self.staged:
            return self.error("ยังไม่มีไฟล์รอบันทึก — ลากไฟล์มาวางก่อน")
        if self.worker:
            return
        rid = self.staged_repo
        dlg = VersionDialog(self, store.highest_version(store.load_repo(rid)))
        if dlg.exec() != QDialog.Accepted:
            return
        self.worker = CommitWorker(rid, dlg.version.text(), dlg.note.text(), self.staged)
        self.worker.done.connect(self.commit_done)
        self.worker.failed.connect(self.commit_failed)
        self.commit_btn.setEnabled(False)
        self.staged_label.setText(f"กำลังแปลงและบันทึก {len(self.staged)} ไฟล์…")
        self.worker.start()

    def commit_finished(self):
        self.worker.wait()
        self.worker = None
        self.commit_btn.setEnabled(True)

    def commit_done(self, vname):
        rid = self.staged_repo
        self.commit_finished()
        self.staged = []
        self.refresh_staged()
        self.load_repos(select=rid)
        QMessageBox.information(self, "สำเร็จ", f"บันทึก {vname} แล้ว")

    def commit_failed(self, msg):
        self.commit_finished()
        self.refresh_staged()
        self.error(f"บันทึกไม่สำเร็จ ไม่มีอะไรถูกบันทึก:\n{msg}")

    def closeEvent(self, e):
        if self.worker:
            e.ignore()  # closing mid-save would leave a temp folder behind
            self.error("กำลังบันทึกเวอร์ชันอยู่ รอให้เสร็จก่อนปิดโปรแกรม")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
