import sys
from pathlib import Path
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLineEdit, QComboBox, QSpinBox, QTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QMessageBox, QLabel, QGroupBox,
    QHeaderView, QDateEdit, QCompleter
)
from PyQt5.QtCore import Qt, QDate, QTimer
from PyQt5.QtGui import QFont, QStringListModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.database import initialize, save_report, update_report, get_suggestions, list_reports, delete_report, summary, pending_count
from common.product_name import normalize_product_name_live
from common.sync_client import synchronize

DB = ROOT / "data" / "production_windows.db"

def jalali_today():
    try:
        import jdatetime
        return jdatetime.date.today().strftime("%Y/%m/%d")
    except Exception:
        return "1405/10/02"

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        initialize(DB)
        self.selected_uuid = None
        self.editing_uuid = None
        self.setWindowTitle("مدیریت گزارش تولید اتصالات PVC")
        self.resize(1250, 850)
        self.build()
        self.refresh()
        self.auto_timer = QTimer(self)
        self.auto_timer.timeout.connect(self.auto_sync)
        self.auto_timer.start(30000)

    def build(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        title = QLabel("مدیریت گزارش تولید اتصالات PVC")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:22px;font-weight:bold;color:#174A70;padding:8px")
        layout.addWidget(title)

        group = QGroupBox("ثبت گزارش تولید")
        form = QFormLayout(group)
        self.date = QLineEdit(jalali_today())
        self.shift = QComboBox(); self.shift.addItems(["روزکار", "شب‌کار"])
        self.machine = QLineEdit(); self.machine.setPlaceholderText("مثلاً دستگاه 1")
        self.product = QLineEdit(); self.product.setPlaceholderText("نام محصول را وارد کنید")
        self._product_normalized_text = ""
        self._product_normalizing = False
        self._product_normalize_timer = QTimer(self)
        self._product_normalize_timer.setSingleShot(True)
        self._product_normalize_timer.setInterval(700)
        self._product_normalize_timer.timeout.connect(self._apply_live_product_normalization)
        self.product.textChanged.connect(self._normalize_product_while_typing)
        self.operator = QLineEdit()
        self._suggestion_models = {}
        self._install_suggestions(self.product, "product_name")
        self._install_suggestions(self.machine, "machine_number")
        self._install_suggestions(self.operator, "operator_name")
        # Enter in product field keeps the entered name unchanged and moves focus forward.
        self.product.returnPressed.connect(self.operator.setFocus)
        self.produced = QSpinBox(); self.produced.setRange(0, 2_000_000_000)
        self.waste = QSpinBox(); self.waste.setRange(0, 2_000_000_000)
        self.description = QTextEdit(); self.description.setMaximumHeight(65)
        form.addRow("تاریخ شمسی (1405/10/02):", self.date)
        form.addRow("شیفت:", self.shift)
        form.addRow("شماره دستگاه:", self.machine)
        form.addRow("نام محصول:", self.product)
        form.addRow("نام اپراتور:", self.operator)
        form.addRow("تعداد تولید:", self.produced)
        form.addRow("تعداد ضایعات:", self.waste)
        form.addRow("توضیحات:", self.description)
        layout.addWidget(group)

        buttons = QHBoxLayout()
        self.save_button = QPushButton("ثبت گزارش"); self.save_button.clicked.connect(self.save)
        delete = QPushButton("حذف گزارش انتخاب‌شده"); delete.clicked.connect(self.remove)
        self.edit_button = QPushButton("ویرایش گزارش انتخاب‌شده"); self.edit_button.clicked.connect(self.edit_selected)
        refresh = QPushButton("به‌روزرسانی فهرست"); refresh.clicked.connect(self.refresh)
        buttons.addWidget(self.save_button); buttons.addWidget(self.edit_button)
        buttons.addWidget(delete); buttons.addWidget(refresh)
        layout.addLayout(buttons)

        search_group = QGroupBox("جستجو")
        search = QHBoxLayout(search_group)
        self.keyword = QLineEdit(); self.keyword.setPlaceholderText("محصول، دستگاه، اپراتور، توضیحات یا تاریخ شمسی")
        self.filter_shift = QComboBox(); self.filter_shift.addItems(["همه", "روزکار", "شب‌کار"])
        find = QPushButton("جستجو"); find.clicked.connect(self.refresh)
        self.keyword.returnPressed.connect(self.refresh)
        self._search_timer = QTimer(self); self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self.refresh)
        self.keyword.textChanged.connect(lambda _t: self._search_timer.start())
        self.filter_shift.currentTextChanged.connect(lambda _t: self.refresh())
        search.addWidget(self.keyword); search.addWidget(self.filter_shift); search.addWidget(find)
        layout.addWidget(search_group)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["شناسه", "تاریخ", "شیفت", "دستگاه", "محصول", "اپراتور", "تولید", "ضایعات", "توضیحات"])
        self.table.setColumnHidden(0, True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.select_row)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self.edit_selected())
        layout.addWidget(self.table)

        sync_row = QHBoxLayout()
        self.server = QLineEdit("http://192.168.1.100:5000")
        self.server.setPlaceholderText("نشانی سرور، مانند http://192.168.1.100:5000")
        sync_btn = QPushButton("همگام‌سازی")
        sync_btn.clicked.connect(self.sync)
        self.status = QLabel("آماده")
        sync_row.addWidget(self.server); sync_row.addWidget(sync_btn); sync_row.addWidget(self.status)
        layout.addLayout(sync_row)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setStyleSheet("""
        QWidget{font-family:Tahoma;font-size:10pt}
        QGroupBox{font-weight:bold;border:1px solid #b8c5d0;border-radius:6px;margin-top:8px;padding:8px}
        QPushButton{padding:8px;background:#236b96;color:white;border-radius:5px}
        QLineEdit,QComboBox,QSpinBox,QTextEdit{padding:5px}
        """)

    def _install_suggestions(self, widget, column):
        model = QStringListModel(self)
        completer = QCompleter(model, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        widget.setCompleter(completer)
        self._suggestion_models[column] = (model, widget)
        widget.textEdited.connect(lambda text, col=column, m=model: self._update_suggestions(col, text, m))

    def _update_suggestions(self, column, prefix, model):
        try:
            model.setStringList(get_suggestions(DB, column, prefix, 40))
        except Exception:
            model.setStringList([])

    def _reset_form(self):
        self.editing_uuid = None
        self.save_button.setText("ثبت گزارش")
        self.date.setText(jalali_today())
        self.shift.setCurrentIndex(0)
        self.product.clear(); self.machine.clear(); self.operator.clear()
        self.produced.setValue(0); self.waste.setValue(0); self.description.clear()

    def edit_selected(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "توجه", "ابتدا یک گزارش را انتخاب کنید.")
            return
        rid = self.table.item(row, 0).text()
        records = list_reports(DB, include_deleted=True)
        record = next((r for r in records if r["report_uuid"] == rid), None)
        if not record:
            QMessageBox.warning(self, "خطا", "گزارش پیدا نشد.")
            return
        self.editing_uuid = rid
        self.date.setText(record["production_date"])
        self.shift.setCurrentText(record["shift"])
        self.machine.setText(record["machine_number"])
        self.product.setText(record["product_name"])
        self.operator.setText(record["operator_name"])
        self.produced.setValue(int(record["produced_quantity"]))
        self.waste.setValue(int(record["waste_quantity"]))
        self.description.setPlainText(record["description"])
        self.save_button.setText("ذخیره ویرایش")

    def _normalize_product_while_typing(self, text):
        if self._product_normalizing:
            return
        if self._product_normalized_text and text.startswith(self._product_normalized_text):
            return
        self._product_normalized_text = ""
        # Short idle delay lets the user finish typing the last dimension.
        self._product_normalize_timer.start()

    def _apply_live_product_normalization(self):
        text = self.product.text()
        normalized = normalize_product_name_live(text)
        if normalized != text:
            self._product_normalizing = True
            try:
                self.product.setText(normalized)
                self.product.setCursorPosition(len(normalized))
                self._product_normalized_text = normalized
            finally:
                self._product_normalizing = False

    def save(self):
        try:
            data = {
                "production_date": self.date.text().strip(),
                "shift": self.shift.currentText(),
                "machine_number": self.machine.text(),
                "product_name": self.product.text(),
                "operator_name": self.operator.text(),
                "produced_quantity": self.produced.value(),
                "waste_quantity": self.waste.value(),
                "description": self.description.toPlainText()
            }
            if self.editing_uuid:
                update_report(DB, self.editing_uuid, data)
                QMessageBox.information(self, "ویرایش", "تغییرات گزارش ذخیره شد.")
            else:
                save_report(DB, data)
                QMessageBox.information(self, "ثبت", "گزارش ذخیره شد.")
            self._reset_form()
            self.refresh()
        except Exception as e:
            QMessageBox.warning(self, "خطا", str(e))

    def refresh(self):
        rows = list_reports(DB, self.keyword.text(), self.filter_shift.currentText())
        self.table.setRowCount(0)
        for i, r in enumerate(rows):
            self.table.insertRow(i)
            vals = [r["report_uuid"], r["production_date"], r["shift"], r["machine_number"],
                    r["product_name"], r["operator_name"], r["produced_quantity"],
                    r["waste_quantity"], r["description"]]
            for j, v in enumerate(vals):
                item = QTableWidgetItem(str(v))
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(i, j, item)
        self.table.resizeColumnsToContents()
        self.table.setColumnHidden(0, True)
        self.selected_uuid = None
        self.status.setText(f"ارسال‌نشده: {pending_count(DB)}")

    def select_row(self):
        row = self.table.currentRow()
        self.selected_uuid = self.table.item(row, 0).text() if row >= 0 else None

    def remove(self):
        if not self.selected_uuid:
            QMessageBox.warning(self, "توجه", "یک گزارش انتخاب کنید.")
            return
        answer = QMessageBox.question(self, "تأیید حذف", "گزارش حذف شود؟",
                                      QMessageBox.Yes | QMessageBox.No)
        if answer == QMessageBox.Yes:
            delete_report(DB, self.selected_uuid)
            self.refresh()

    def auto_sync(self):
        if pending_count(DB) == 0:
            # دریافت تغییرات سایر دستگاه‌ها نیز لازم است؛ پس حتی با صف خالی sync می‌کنیم.
            pass
        try:
            synchronize(DB, self.server.text(), timeout=3)
            self.refresh()
        except Exception:
            self.status.setText(f"آفلاین | ارسال‌نشده: {pending_count(DB)}")

    def sync(self):
        try:
            result = synchronize(DB, self.server.text())
            QMessageBox.information(self, "همگام‌سازی",
                f"ارسال/تأیید: {result['sent']}\nدریافت: {result['received']}\nباقی‌مانده: {result['pending']}")
            self.refresh()
        except Exception as e:
            QMessageBox.warning(self, "عدم اتصال", f"همگام‌سازی انجام نشد:\n{e}\nاطلاعات محلی محفوظ است.")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)
    w = MainWindow(); w.show()
    sys.exit(app.exec_())
