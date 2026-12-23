import os
from pathlib import Path
from kivy.app import App
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.button import Button
from kivy.uix.dropdown import DropDown
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.metrics import dp
from kivy.core.window import Window
from kivy.clock import Clock
import threading

APP_DIR = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(APP_DIR))
from common.database import initialize, save_report, update_report, get_suggestions, list_reports, delete_report, pending_count
from common.product_name import normalize_product_name_live
from common.sync_client import synchronize

class PVCApp(App):
    def build(self):
        self.title = "تولید اتصالات PVC"
        self.db = os.path.join(self.user_data_dir, "production_mobile.db")
        initialize(self.db)
        Window.softinput_mode = "below_target"
        root = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6))
        root.add_widget(Label(text="مدیریت گزارش تولید اتصالات PVC", size_hint_y=None,
                              height=dp(42), bold=True, font_size="18sp"))
        self.date = self.field(root, "تاریخ شمسی (1405/10/02)")
        self.shift = Spinner(text="روزکار", values=("روزکار", "شب‌کار"),
                             size_hint_y=None, height=dp(44))
        root.add_widget(self.shift)
        self.machine = self.field(root, "شماره دستگاه")
        self.product = self.field(root, "نام محصول")
        self._product_normalized_text = ""
        self._product_normalizing = False
        self._product_normalize_event = None
        self.product.bind(text=self._normalize_product_while_typing)
        self.operator = self.field(root, "نام اپراتور")
        self._suggestion_dropdowns = {}
        self._install_suggestions(self.product, "product_name")
        self._install_suggestions(self.machine, "machine_number")
        self._install_suggestions(self.operator, "operator_name")
        self.editing_uuid = None
        # Enter in product field keeps the entered name unchanged and moves focus forward.
        self.product.bind(on_text_validate=self._product_enter)
        self.produced = self.field(root, "تعداد تولید", numeric=True)
        self.waste = self.field(root, "تعداد ضایعات", numeric=True)
        self.description = self.field(root, "توضیحات")
        self.save_button = Button(text="ثبت گزارش (ذخیره محلی)", size_hint_y=None, height=dp(46))
        self.save_button.bind(on_press=self.save); root.add_widget(self.save_button)
        self.keyword = TextInput(hint_text="محصول، دستگاه، اپراتور، توضیحات یا تاریخ شمسی", multiline=False, size_hint_y=None,
                                 height=dp(42), halign="right")
        root.add_widget(self.keyword)
        self._search_event = None
        self.keyword.bind(text=self._schedule_live_search)
        filter_row = BoxLayout(size_hint_y=None, height=dp(42))
        self.filter = Spinner(text="همه", values=("همه", "روزکار", "شب‌کار"))
        self.filter.bind(text=lambda *_: self.refresh())
        find = Button(text="جستجو")
        find.bind(on_press=self.refresh)
        filter_row.add_widget(self.filter); filter_row.add_widget(find)
        root.add_widget(filter_row)
        self.listbox = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(5))
        self.listbox.bind(minimum_height=self.listbox.setter("height"))
        scroll = ScrollView(); scroll.add_widget(self.listbox); root.add_widget(scroll)
        self.server = TextInput(text="http://192.168.1.100:5000",
                                hint_text="نشانی سرور", multiline=False,
                                size_hint_y=None, height=dp(42))
        root.add_widget(self.server)
        sync = Button(text="همگام‌سازی با سرور", size_hint_y=None, height=dp(46))
        sync.bind(on_press=self.sync); root.add_widget(sync)
        self.status = Label(text="آفلاین هم می‌توانید گزارش ثبت کنید.",
                            size_hint_y=None, height=dp(35))
        root.add_widget(self.status)
        self.refresh()
        Clock.schedule_interval(self.auto_sync, 30)
        return root

    def _install_suggestions(self, widget, column):
        dropdown = DropDown(auto_width=False, width=dp(260))
        self._suggestion_dropdowns[column] = dropdown
        widget.bind(text=lambda instance, text, col=column: self._show_suggestions(instance, col, text))

    def _show_suggestions(self, widget, column, text):
        dropdown = self._suggestion_dropdowns[column]
        dropdown.dismiss()
        dropdown.clear_widgets()
        if not widget.focus or not text.strip():
            return
        try:
            suggestions = get_suggestions(self.db, column, text, 12)
        except Exception:
            suggestions = []
        for value in suggestions:
            btn = Button(text=str(value), size_hint_y=None, height=dp(42))
            btn.bind(on_release=lambda item, val=value, target=widget, menu=dropdown:
                     self._choose_suggestion(target, val, menu))
            dropdown.add_widget(btn)
        if suggestions and widget.get_root_window():
            dropdown.open(widget)

    def _choose_suggestion(self, widget, value, dropdown):
        widget.text = str(value)
        widget.cursor = (len(widget.text), 0)
        dropdown.dismiss()

    def _schedule_live_search(self, *_):
        if self._search_event is not None:
            self._search_event.cancel()
        self._search_event = Clock.schedule_once(lambda _dt: self.refresh(), 0.3)

    def _reset_form(self):
        self.editing_uuid = None
        self.save_button.text = "ثبت گزارش (ذخیره محلی)"
        # Keep the entered production date for the next report.
        self.shift.text = "روزکار"
        self.machine.text = ""; self.product.text = ""; self.operator.text = ""
        self.produced.text = ""; self.waste.text = ""; self.description.text = ""

    def edit_report(self, record):
        self.editing_uuid = record["report_uuid"]
        self.date.text = record["production_date"]
        self.shift.text = record["shift"]
        self.machine.text = record["machine_number"]
        self.product.text = record["product_name"]
        self.operator.text = record["operator_name"]
        self.produced.text = str(record["produced_quantity"])
        self.waste.text = str(record["waste_quantity"])
        self.description.text = record["description"]
        self.save_button.text = "ذخیره ویرایش"

    def _normalize_product_while_typing(self, instance, text):
        if self._product_normalizing:
            return
        if self._product_normalized_text and text.startswith(self._product_normalized_text):
            return
        self._product_normalized_text = ""
        if self._product_normalize_event is not None:
            self._product_normalize_event.cancel()
        self._product_normalize_event = Clock.schedule_once(
            lambda _dt: self._apply_live_product_normalization(instance), 0.7)

    def _apply_live_product_normalization(self, instance):
        text = instance.text
        normalized = normalize_product_name_live(text)
        if normalized != text:
            self._product_normalizing = True
            try:
                instance.text = normalized
                instance.cursor = (len(normalized), 0)
                self._product_normalized_text = normalized
            finally:
                self._product_normalizing = False
        self._product_normalize_event = None

    def _product_enter(self, instance):
        # Do not alter the product text when Enter is pressed.
        self.operator.focus = True

    def field(self, parent, hint, numeric=False):
        w = TextInput(hint_text=hint, multiline=False, halign="right",
                      input_filter="int" if numeric else None,
                      size_hint_y=None, height=dp(42))
        parent.add_widget(w)
        return w

    def message(self, text):
        box = BoxLayout(orientation="vertical", padding=dp(10))
        box.add_widget(Label(text=text))
        b = Button(text="تأیید", size_hint_y=None, height=dp(42))
        pop = Popup(title="پیام", content=box, size_hint=(.85, .35))
        b.bind(on_press=pop.dismiss); box.add_widget(b); pop.open()

    def save(self, *_):
        try:
            data = {
                "production_date": self.date.text.strip(),
                "shift": self.shift.text,
                "machine_number": self.machine.text,
                "product_name": self.product.text,
                "operator_name": self.operator.text,
                "produced_quantity": int(self.produced.text or 0),
                "waste_quantity": int(self.waste.text or 0),
                "description": self.description.text
            }
            if self.editing_uuid:
                update_report(self.db, self.editing_uuid, data)
                self.message("ویرایش گزارش در گوشی ذخیره شد.")
            else:
                save_report(self.db, data)
                self.message("گزارش در گوشی ذخیره شد؛ برای ارسال به سرور نیاز به اتصال نیست.")
            self._reset_form()
            self.refresh()
        except Exception as e:
            self.message(str(e))

    def refresh(self, *_):
        self.listbox.clear_widgets()
        rows = list_reports(self.db, self.keyword.text, self.filter.text)
        for r in rows:
            card = BoxLayout(orientation="vertical", size_hint_y=None,
                             height=dp(145), padding=dp(5), spacing=dp(3))
            card.add_widget(Label(
                text=f"{r['production_date']} | {r['shift']} | دستگاه {r['machine_number']}\n"
                     f"{r['product_name']} | اپراتور: {r['operator_name']}\n"
                     f"تولید: {r['produced_quantity']} | ضایعات: {r['waste_quantity']}",
                halign="right"))
            actions = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(5))
            edit_btn = Button(text="ویرایش")
            edit_btn.bind(on_press=lambda _, record=r: self.edit_report(record))
            btn = Button(text="حذف")
            btn.bind(on_press=lambda _, rid=r["report_uuid"]: self.confirm_delete(rid))
            actions.add_widget(edit_btn); actions.add_widget(btn)
            card.add_widget(actions); self.listbox.add_widget(card)

    def confirm_delete(self, rid):
        box = BoxLayout(orientation="vertical", padding=dp(8))
        box.add_widget(Label(text="گزارش حذف شود؟"))
        row = BoxLayout(size_hint_y=None, height=dp(42))
        pop = Popup(title="تأیید حذف", content=box, size_hint=(.85, .3))
        yes = Button(text="بله"); no = Button(text="خیر")
        yes.bind(on_press=lambda *_: (delete_report(self.db, rid), pop.dismiss(), self.refresh()))
        no.bind(on_press=pop.dismiss)
        row.add_widget(yes); row.add_widget(no); box.add_widget(row); pop.open()

    def auto_sync(self, _dt):
        self._start_sync(show_errors=False)

    def sync(self, *_):
        self._start_sync(show_errors=True)

    def _start_sync(self, show_errors):
        if getattr(self, "sync_running", False):
            return
        self.sync_running = True
        server_url = self.server.text.strip()
        def worker():
            try:
                result = synchronize(self.db, server_url, timeout=5)
                Clock.schedule_once(lambda dt: self._sync_done(result, None), 0)
            except Exception as exc:
                Clock.schedule_once(lambda dt: self._sync_done(None, str(exc), show_errors), 0)
        threading.Thread(target=worker, daemon=True).start()

    def _sync_done(self, result, error, show_errors=False):
        self.sync_running = False
        if error is None:
            self.status.text = (f"همگام شد | ارسال: {result['sent']} | "
                                f"دریافت: {result['received']} | معوق: {result['pending']}")
            self.refresh()
        else:
            self.status.text = f"آفلاین | گزارش‌های معوق: {pending_count(self.db)}"
            if show_errors:
                self.message("اطلاعات در گوشی محفوظ است.\n" + error)

if __name__ == "__main__":
    PVCApp().run()
