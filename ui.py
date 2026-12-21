"""Qt interface and user interaction."""

import os
import sys
import time
from datetime import (
    datetime,
)
import cv2
import numpy as np
import core
from core import (
    save_cfg,
    order_pts,
    shift_of,
    fmt_sec,
    parse_days,
    available_days,
    dataset_counts,
    ZONE_ORDER,
    ZONE_INFO,
)

from . import APP
from .engine import Engine
from .print_panel import make_print_card

def run_qt(cfg):
    from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QDate, Signal
    from PySide6.QtGui import (
        QColor,
        QFont,
        QPainter,
        QPen,
        QImage,
        QPolygonF,
        QKeySequence,
        QShortcut,
        QFontMetricsF,
        QPainterPath,
        QFontDatabase,
        QAction,
    )
    from PySide6.QtWidgets import (
        QApplication,
        QMainWindow,
        QWidget,
        QFrame,
        QLabel,
        QPushButton,
        QHBoxLayout,
        QVBoxLayout,
        QGridLayout,
        QProgressBar,
        QListWidget,
        QListWidgetItem,
        QFileDialog,
        QInputDialog,
        QDialog,
        QDateEdit,
        QDialogButtonBox,
        QFormLayout,
        QGraphicsDropShadowEffect,
        QButtonGroup,
        QSizePolicy,
        QCheckBox,
        QMenu,
        QComboBox,
        QSpinBox,
        QPlainTextEdit,
        QRadioButton,
    )

    P = dict(
        bg="#F3F5F9",
        card="#FFFFFF",
        border="#E3E8EF",
        text="#0F172A",
        muted="#64748B",
        dim="#94A3B8",
        primary="#1D4ED8",
        primary_l="#DBEAFE",
        green="#16A34A",
        green_l="#DCFCE7",
        amber="#D97706",
        amber_l="#FEF3C7",
        red="#DC2626",
        red_l="#FEE2E2",
        teal="#0D9488",
        teal_l="#CCFBF1",
        slate_l="#F1F5F9",
        purple="#7C3AED",
        purple_l="#EDE9FE",
        video="#0B1220",
    )
    ZC = {z: ZONE_INFO[z]["color"] for z in ZONE_ORDER}
    ZL = {"glass": "#DBEAFE", "paper": "#FFEDD5", "pallet": "#EDE9FE"}

    app = QApplication.instance() or QApplication(sys.argv)
    fams = set(QFontDatabase.families())
    UI_FONT = next((f for f in ("Segoe UI", "Inter", "Roboto", "Noto Sans", "Liberation Sans", "Arial")
                    if f in fams), app.font().family())
    NUM_FONT = next((f for f in ("Bahnschrift", "Segoe UI", "Inter", "Roboto", "Liberation Sans", "Arial")
                     if f in fams), UI_FONT)
    app.setFont(QFont(UI_FONT, 10))

    app.setStyleSheet(f"""
    QMainWindow, QWidget#root {{ background: {P['bg']}; }}
    QLabel {{ color: {P['text']}; }}
    QFrame#card {{ background: {P['card']}; border: 1px solid {P['border']}; border-radius: 16px; }}
    QFrame#header {{ background: #FFFFFF; border-bottom: 1px solid {P['border']}; }}
    QLabel#cardTitle {{ color: {P['muted']}; font-size: 13px; font-weight: 700; letter-spacing: 1px; }}
    QLabel#muted {{ color: {P['muted']}; font-size: 13px; }}
    QPushButton {{ border: 1px solid {P['border']}; border-radius: 10px; padding: 9px 14px;
                   background: #FFFFFF; color: {P['text']}; font-size: 13px; font-weight: 600; }}
    QPushButton:hover {{ background: {P['slate_l']}; border-color: #CBD5E1; }}
    QPushButton:pressed {{ background: #E2E8F0; }}
    QPushButton:disabled {{ color: #CBD5E1; background: #FAFBFC; border-color: #EEF2F6; }}
    QPushButton:checked {{ background: {P['primary_l']}; border-color: {P['primary']}; color: {P['primary']}; }}
    QPushButton::menu-indicator {{ subcontrol-position: right center; right: 8px; }}
    QPushButton[kind="primary"] {{ background: {P['primary']}; color: white; border: none; }}
    QPushButton[kind="primary"]:hover {{ background: #1E40AF; }}
    QPushButton[kind="teal"] {{ background: {P['teal_l']}; color: #0F766E; border: 1px solid #99F6E4; }}
    QPushButton[kind="teal"]:hover {{ background: #99F6E4; }}
    QPushButton[kind="amber"] {{ background: {P['amber_l']}; color: #92400E; border: 1px solid #FCD34D; }}
    QPushButton[kind="amber"]:hover {{ background: #FDE68A; }}
    QPushButton[kind="violet"] {{ background: {P['purple_l']}; color: #5B21B6; border: 1px solid #C4B5FD; }}
    QPushButton[kind="violet"]:hover {{ background: #DDD6FE; }}
    QPushButton[kind="danger"] {{ background: #FFFFFF; color: {P['red']}; border: 1px solid #FCA5A5; }}
    QPushButton[kind="danger"]:hover {{ background: {P['red_l']}; }}
    QPushButton[kind="rec"]:checked {{ background: {P['red']}; color: white; border: none; }}
    QPushButton[kind="purple"] {{ background: {P['purple']}; color: white; border: none; font-size: 14px; }}
    QPushButton[kind="purple"]:hover {{ background: #6D28D9; }}
    QPushButton[kind="big"] {{ font-size: 20px; font-weight: 800; padding: 6px; }}
    QPushButton[kind="seg"] {{ min-width: 46px; font-size: 15px; font-weight: 800; padding: 6px 10px; }}
    QPushButton[kind="teal"]:disabled, QPushButton[kind="primary"]:disabled, QPushButton[kind="violet"]:disabled,
    QPushButton[kind="amber"]:disabled {{ color: #CBD5E1; background: #F8FAFC; border: 1px solid #EEF2F6; }}
    QProgressBar {{ background: {P['slate_l']}; border: none; border-radius: 6px; height: 12px; }}
    QProgressBar::chunk {{ background: {P['primary']}; border-radius: 6px; }}
    QProgressBar[full="true"]::chunk {{ background: {P['amber']}; }}
    QListWidget {{ border: none; background: transparent; font-size: 13px; }}
    QListWidget::item {{ padding: 3px 2px; border-bottom: 1px solid #F1F5F9; }}
    QDialog {{ background: #FFFFFF; }}
    QMenu {{ background: #FFFFFF; border: 1px solid {P['border']}; padding: 6px; font-size: 13px; }}
    QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {P['slate_l']}; color: {P['text']}; }}
    QDateEdit, QComboBox, QSpinBox {{ padding: 6px; border: 1px solid {P['border']}; border-radius: 8px;
                                      font-size: 13px; background: white; }}
    QPlainTextEdit {{ border: 1px solid {P['border']}; border-radius: 10px; background: #F8FAFC;
                      font-family: Consolas, 'DejaVu Sans Mono', monospace; font-size: 12px; }}
    """)

    def shadow(w):
        e = QGraphicsDropShadowEffect(w)
        e.setBlurRadius(24)
        e.setOffset(0, 4)
        e.setColor(QColor(15, 23, 42, 22))
        w.setGraphicsEffect(e)
        return w

    def card():
        f = QFrame()
        f.setObjectName("card")
        return shadow(f)

    def title(t):
        l = QLabel(t)
        l.setObjectName("cardTitle")
        return l

    def btn(text, kind=None, tip="", slot=None):
        b = QPushButton(text)
        if kind:
            b.setProperty("kind", kind)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.PointingHandCursor)
        if tip:
            b.setToolTip(tip)
        if slot:
            b.clicked.connect(slot)
        return b

    def set_pill(lbl, text, fg, bg, size=12):
        if lbl.text() != text:
            lbl.setText(text)
        ss = (f"color:{fg}; background:{bg}; border-radius:12px; padding:0px 12px; "
              f"font-size:{size}px; font-weight:700;")
        if lbl.styleSheet() != ss:
            lbl.setStyleSheet(ss)
        if lbl.height() != 26:
            lbl.setFixedHeight(26)

    def pill():
        l = QLabel()
        l.setAlignment(Qt.AlignCenter)
        return l

    STATE_COL = {"PAPER": (P["green"], P["green_l"]), "GLASS": (P["amber"], P["amber_l"]),
                 "BUSY": (P["red"], P["red_l"]), "IDLE": (P["muted"], P["slate_l"])}

    # ---------------- big painted number
    class BigValue(QWidget):
        def __init__(self, size_ratio=0.9, weight=QFont.Black):
            super().__init__()
            self.text, self.color, self.suffix = "0", QColor(P["text"]), ""
            self.ratio, self.weight = size_ratio, weight
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.setMinimumHeight(30)

        def set(self, text, color, suffix=""):
            if (text, color, suffix) != (self.text, self.color.name(), self.suffix):
                self.text, self.color, self.suffix = text, QColor(color), suffix
                self.update()

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.rect())
            px = r.height() * self.ratio
            f, f2 = QFont(NUM_FONT), QFont(NUM_FONT)
            f.setWeight(self.weight)
            f2.setWeight(QFont.Bold)
            while True:
                f.setPixelSize(max(8, int(px)))
                f2.setPixelSize(max(8, int(px * 0.42)))
                w1 = QFontMetricsF(f).horizontalAdvance(self.text)
                w2 = QFontMetricsF(f2).horizontalAdvance(self.suffix) if self.suffix else 0
                if w1 + w2 <= r.width() * 0.94 or px < 10:
                    break
                px *= 0.92
            fm = QFontMetricsF(f)
            base = r.center().y() + (fm.ascent() - fm.descent()) / 2
            x = r.center().x() - (w1 + w2) / 2
            p.setFont(f)
            p.setPen(self.color)
            p.drawText(QPointF(x, base), self.text)
            if self.suffix:
                p.setFont(f2)
                p.setPen(QColor(P["dim"]))
                p.drawText(QPointF(x + w1 + 6, base), self.suffix)

    # ---------------- video widget
    class VideoView(QWidget):
        clicked_norm = Signal(float, float)

        def __init__(self):
            super().__init__()
            self.setMinimumSize(480, 300)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.img = None
            self.fw = self.fh = 0
            self.zones = {}          # zone -> (roi, state, mode)
            self.roi_edit = None     # (zone, pts)
            self.debug_imgs = None
            self.status = ""
            self.progress = None
            self.rec = None
            self._map = None

        def set_frame(self, frame):
            if frame is None:
                self.img = None
                return
            self.fh, self.fw = frame.shape[:2]
            dpr = self.devicePixelRatioF()
            sc = min(self.width() * dpr / self.fw, self.height() * dpr / self.fh, 1.0)
            fr = cv2.resize(frame, (max(1, int(self.fw * sc)), max(1, int(self.fh * sc))),
                            interpolation=cv2.INTER_AREA) if sc < 1 else frame
            rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            h, w = rgb.shape[:2]
            self.img = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()

        def mousePressEvent(self, e):
            if self.roi_edit is None or self._map is None or e.button() != Qt.LeftButton:
                return
            ox, oy, dw, dh = self._map
            nx, ny = (e.position().x() - ox) / dw, (e.position().y() - oy) / dh
            if 0 <= nx <= 1 and 0 <= ny <= 1:
                self.clicked_norm.emit(nx, ny)

        def _pill(self, p, x, y, text, fg, bg, size=12):
            f = QFont(UI_FONT)
            f.setPixelSize(size)
            f.setBold(True)
            fm = QFontMetricsF(f)
            w, h = fm.horizontalAdvance(text) + 22, size + 14
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, w, h), h / 2, h / 2)
            p.fillPath(path, QColor(bg))
            p.setFont(f)
            p.setPen(QColor(fg))
            p.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            clip = QPainterPath()
            clip.addRoundedRect(r, 14, 14)
            p.setClipPath(clip)
            p.fillRect(r, QColor(P["video"]))
            if self.img is None:
                f = QFont(UI_FONT)
                f.setPixelSize(28)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor("#E2E8F0"))
                p.drawText(r.adjusted(0, -40, 0, -40), Qt.AlignCenter, "No video source")
                f.setPixelSize(15)
                f.setBold(False)
                p.setFont(f)
                p.setPen(QColor("#94A3B8"))
                p.drawText(r.adjusted(0, 30, 0, 30), Qt.AlignCenter,
                           "Click  Open Video  to test a file    or    Camera  for real-time")
                self._map = None
                return
            sc = min(r.width() / self.fw, r.height() / self.fh)
            dw, dh = self.fw * sc, self.fh * sc
            ox, oy = r.x() + (r.width() - dw) / 2, r.y() + (r.height() - dh) / 2
            self._map = (ox, oy, dw, dh)
            p.drawImage(QRectF(ox, oy, dw, dh), self.img)

            def to_pt(x, y):
                return QPointF(ox + x * dw, oy + y * dh)

            edit_zone = self.roi_edit[0] if self.roi_edit else None
            missing = []
            for z in ZONE_ORDER:
                roi, state, mode = self.zones.get(z, (None, "", "rule"))
                if not roi:
                    missing.append(ZONE_INFO[z]["title"])
                    continue
                if z == edit_zone:
                    continue
                col = QColor(ZC[z])
                poly = QPolygonF([to_pt(x, y) for x, y in order_pts(roi)])
                fill = QColor(col)
                fill.setAlpha(45 if state in ("BUSY", "GLASS") else 20)
                p.setBrush(fill)
                p.setPen(QPen(col, 3 if state != "BUSY" else 4))
                p.drawPolygon(poly)
                p.setBrush(col)
                for q in poly:
                    p.drawEllipse(q, 4.5, 4.5)
                tl = poly[0]
                self._pill(p, tl.x(), max(oy + 6, tl.y() - 32),
                           f"{ZONE_INFO[z]['title'].upper()}  ·  {state}  ·  {mode.upper()}", "#FFFFFF", col.name(), 12)
            if missing and self.roi_edit is None:
                self._pill(p, ox + 14, oy + dh - 74, "No ROI: " + ", ".join(missing) + "  —  click  Set ROI",
                           "#FFFFFF", "#475569", 12)

            if self.roi_edit is not None:
                z, pts_n = self.roi_edit
                col = QColor(ZC[z])
                pts = [to_pt(x, y) for x, y in pts_n]
                p.setPen(QPen(col, 3))
                p.setBrush(Qt.NoBrush)
                if len(pts) > 1:
                    if len(pts) == 4:
                        p.drawPolygon(QPolygonF(pts))
                    else:
                        p.drawPolyline(QPolygonF(pts))
                p.setBrush(col)
                for q in pts:
                    p.drawEllipse(q, 7, 7)
                bar = QRectF(r.x() + 14, r.y() + 14, r.width() - 28, 44)
                path = QPainterPath()
                path.addRoundedRect(bar, 12, 12)
                p.fillPath(path, QColor(15, 23, 42, 235))
                f = QFont(UI_FONT)
                f.setPixelSize(15)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(ZL[z]))
                p.drawText(bar, Qt.AlignCenter,
                           f"SET ROI  {ZONE_INFO[z]['title'].upper()}  —  click 4 corners ({len(pts)}/4)    "
                           f"Enter = OK    Backspace = undo    Esc = cancel")

            if self.debug_imgs and self.roi_edit is None:
                y = oy + 14
                for name, im in self.debug_imgs:
                    w = 180
                    h = w * im.height() / im.width()
                    x = r.right() - w - 14
                    p.drawImage(QRectF(x, y, w, h), im)
                    p.setPen(QPen(QColor("#FFFFFF"), 1))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(QRectF(x, y, w, h))
                    self._pill(p, x + 4, y + 4, name, "#FFFFFF", "#0F172A", 10)
                    y += h + 8

            if self.rec:
                self._pill(p, r.right() - 260, r.bottom() - 44, self.rec, "#FFFFFF", P["red"], 12)
            if self.status:
                self._pill(p, r.x() + 14, r.bottom() - 44, self.status, "#E2E8F0", "#1E293B", 12)
            if self.progress is not None:
                y = r.bottom() - 8
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#334155"))
                p.drawRoundedRect(QRectF(r.x() + 14, y - 4, r.width() - 28, 4), 2, 2)
                p.setBrush(QColor("#38BDF8"))
                p.drawRoundedRect(QRectF(r.x() + 14, y - 4, (r.width() - 28) * self.progress, 4), 2, 2)

    class Meter(QWidget):
        def __init__(self):
            super().__init__()
            self.setFixedHeight(14)
            self.v, self.marks, self.color = 0.0, [], QColor(P["primary"])

        def set(self, v, color, marks=()):
            self.v, self.color, self.marks = max(0.0, min(1.0, v)), QColor(color), list(marks)
            self.update()

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.rect()).adjusted(0, 3, 0, -3)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(P["slate_l"]))
            p.drawRoundedRect(r, 4, 4)
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(r.x(), r.y(), max(8, r.width() * self.v), r.height()), 4, 4)
            for v, c in self.marks:
                x = r.x() + r.width() * v
                p.setBrush(QColor(c))
                p.drawRoundedRect(QRectF(x - 2, 0, 4, self.height()), 2, 2)

    class Stat(QWidget):
        def __init__(self, label, big=False):
            super().__init__()
            v = QVBoxLayout(self)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(0)
            self.lbl = QLabel(label)
            self.lbl.setAlignment(Qt.AlignCenter)
            self.val = BigValue(0.80 if big else 0.70, QFont.Bold)
            v.addWidget(self.lbl)
            v.addWidget(self.val, 1)
            self.base = label
            self.set("--", P["dim"])

        def set(self, text, color, label=None, lcolor=None):
            self.val.set(text, color)
            t = label or self.base
            ss = f"color:{lcolor or P['muted']}; font-size:12px; font-weight:700; letter-spacing:1px;"
            if self.lbl.text() != t:
                self.lbl.setText(t)
            if self.lbl.styleSheet() != ss:
                self.lbl.setStyleSheet(ss)

    # ---------------- report dialog
    class ReportDialog(QDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.setWindowTitle("Daily Report (CSV)")
            self.setMinimumWidth(380)
            v = QVBoxLayout(self)
            v.setSpacing(14)
            h = QLabel("Daily Report")
            h.setStyleSheet("font-size:20px; font-weight:800;")
            v.addWidget(h)
            days = available_days(parent.eng.cfg)
            info = QLabel("Data available: " + (", ".join(days[-7:]) if days else "-"))
            info.setObjectName("muted")
            info.setWordWrap(True)
            v.addWidget(info)
            form = QFormLayout()
            today = QDate.currentDate()
            self.d0, self.d1 = QDateEdit(today), QDateEdit(today)
            for d in (self.d0, self.d1):
                d.setCalendarPopup(True)
                d.setDisplayFormat("dd/MM/yyyy")
            form.addRow("From", self.d0)
            form.addRow("To", self.d1)
            v.addLayout(form)
            self.open_chk = QCheckBox("Open in Excel after create")
            self.open_chk.setChecked(bool(cfg.get("open_report_after", True)))
            v.addWidget(self.open_chk)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText("Create report")
            bb.button(QDialogButtonBox.Ok).setProperty("kind", "primary")
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
            v.addWidget(bb)

        def days(self):
            a, b = self.d0.date().toString("yyyyMMdd"), self.d1.date().toString("yyyyMMdd")
            if a > b:
                a, b = b, a
            return parse_days(f"{a}-{b}")

    # ---------------- train dialog (non-modal)
    class TrainDialog(QDialog):
        def __init__(self, main):
            super().__init__(main)
            self.main, self.eng = main, main.eng
            self.setWindowTitle("Train classifier (SVM)")
            self.setMinimumSize(560, 640)
            self.setModal(False)
            v = QVBoxLayout(self)
            v.setSpacing(10)
            h = QLabel("Train classifier")
            h.setStyleSheet("font-size:20px; font-weight:800;")
            v.addWidget(h)
            tip = QLabel("1) เลือก ROI   2) เก็บภาพแต่ละ class (แนะนำ 50-150 ภาพ/class, หลายช่วงเวลา/แสง/รุ่นกระจก)"
                         "   3) Train   4) ดู accuracy แล้วเลือกโหมด SVM")
            tip.setObjectName("muted")
            tip.setWordWrap(True)
            v.addWidget(tip)

            row = QHBoxLayout()
            row.addWidget(QLabel("ROI"))
            self.zone = QComboBox()
            for z in ZONE_ORDER:
                self.zone.addItem(f"{ZONE_INFO[z]['title']}  —  {ZONE_INFO[z]['desc']}", z)
            self.zone.currentIndexChanged.connect(self.rebuild)
            row.addWidget(self.zone, 1)
            v.addLayout(row)

            self.cls_box = QGridLayout()
            self.cls_box.setHorizontalSpacing(8)
            v.addWidget(title("1  CAPTURE (current frame)"))
            v.addLayout(self.cls_box)

            v.addWidget(title("2  AUTO RECORD (while video plays)"))
            rr = QHBoxLayout()
            self.rec_cls = QComboBox()
            rr.addWidget(QLabel("Label"))
            rr.addWidget(self.rec_cls, 1)
            rr.addWidget(QLabel("every"))
            self.every = QSpinBox()
            self.every.setRange(1, 50)
            self.every.setValue(3)
            self.every.setSuffix(" frame")
            rr.addWidget(self.every)
            rr.addWidget(QLabel("max"))
            self.maxn = QSpinBox()
            self.maxn.setRange(10, 2000)
            self.maxn.setValue(150)
            rr.addWidget(self.maxn)
            v.addLayout(rr)
            self.rec_btn = btn("●  Record", "rec", "", self.toggle_rec)
            self.rec_btn.setCheckable(True)
            v.addWidget(self.rec_btn)
            warn = QLabel("“AUTO (rule)” = ใช้ RULE ติด label ให้อัตโนมัติ (เร็ว แต่มี label ผิดได้ — "
                          "ควรเปิดโฟลเดอร์ลบภาพที่ผิดก่อน Train)")
            warn.setObjectName("muted")
            warn.setWordWrap(True)
            v.addWidget(warn)

            v.addWidget(title("3  TRAIN"))
            tr = QHBoxLayout()
            tr.addWidget(QLabel("Feature"))
            self.kind = QComboBox()
            for k in ("hist", "hist+hog", "hog"):
                self.kind.addItem(k)
            self.kind.setCurrentText(cfg.get("svm_feature", "hist"))
            tr.addWidget(self.kind)
            tr.addStretch(1)
            tr.addWidget(btn("Open folder", None, "", self.open_folder))
            tr.addWidget(btn("Clear data", "danger", "", self.clear_data))
            self.train_btn = btn("Train", "primary", "", self.train)
            tr.addWidget(self.train_btn)
            v.addLayout(tr)
            self.out = QPlainTextEdit()
            self.out.setReadOnly(True)
            v.addWidget(self.out, 1)

            v.addWidget(title("4  MODE"))
            mr = QHBoxLayout()
            self.r_rule, self.r_svm = QRadioButton("RULE (color / motion)"), QRadioButton("SVM (trained model)")
            self.r_rule.toggled.connect(lambda on: on and self.set_mode("rule"))
            self.r_svm.toggled.connect(lambda on: on and self.set_mode("svm"))
            mr.addWidget(self.r_rule)
            mr.addWidget(self.r_svm)
            mr.addStretch(1)
            mr.addWidget(btn("Close", None, "", self.close))
            v.addLayout(mr)
            self.cnt_lbls = {}
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.refresh)
            self.timer.start(300)
            self.rebuild()

        def z(self):
            return self.zone.currentData()

        def rebuild(self):
            while self.cls_box.count():
                w = self.cls_box.takeAt(0).widget()
                if w:
                    w.deleteLater()
            self.cnt_lbls = {}
            z = self.z()
            for i, c in enumerate(ZONE_INFO[z]["classes"]):
                b = btn(f"+  {c}", "violet", "", lambda _=False, c=c: self.cap(c))
                self.cls_box.addWidget(b, 0, i)
                l = QLabel("0")
                l.setAlignment(Qt.AlignCenter)
                l.setStyleSheet("font-size:22px; font-weight:800;")
                self.cls_box.addWidget(l, 1, i)
                self.cnt_lbls[c] = l
            self.rec_cls.clear()
            self.rec_cls.addItems(ZONE_INFO[z]["classes"] + ["AUTO (rule)"])
            self.show_meta()
            self.sync_mode()
            self.refresh()

        def sync_mode(self):
            z = self.z()
            ok = self.eng.zones[z].clf.ok
            self.r_svm.setEnabled(ok)
            for r in (self.r_rule, self.r_svm):
                r.blockSignals(True)
            (self.r_svm if cfg["zones"][z]["mode"] == "svm" and ok else self.r_rule).setChecked(True)
            for r in (self.r_rule, self.r_svm):
                r.blockSignals(False)

        def show_meta(self):
            clf = self.eng.zones[self.z()].clf
            if clf.ok:
                self.out.setPlainText(self.fmt(clf.meta))
            else:
                self.out.setPlainText("No model yet for this ROI.")

        def fmt(self, r):
            if not r.get("ok", True) and "val_acc" not in r:
                return "Train failed: " + r.get("msg", "")
            cls = r["classes"]
            s = [f"Zone {r['zone']}   feature {r['kind']}   trained {r.get('trained', '')}",
                 f"Samples  " + "   ".join(f"{c}={r['counts'][c]}" for c in cls),
                 f"Train {r['n_train']}  /  Validation {r['n_val']}  (validation = ภาพที่แยกไว้ ไม่ได้ใช้เทรน)",
                 f"Validation accuracy:  {r['val_acc'] * 100:.1f} %",
                 f"SVM RBF   C={r['C']:g}   gamma={r['gamma']:.3g}   time {r.get('sec', 0)} s", "",
                 "Confusion (row = true, col = predicted)",
                 " " * 10 + "".join(f"{c[:8]:>9s}" for c in cls)]
            for c, row in zip(cls, r["confusion"]):
                s.append(f"{c[:8]:>9s} " + "".join(f"{v:9d}" for v in row))
            s += ["", "หมายเหตุ: accuracy นี้วัดจากภาพชุดเดียวกับที่เก็บมา ถ้าภาพมาจากวิดีโอเดียว/แสงเดียว",
                  "ค่าจะสูงกว่าการใช้งานจริง  ควรทดสอบกับวิดีโออีกวัน/อีกกะก่อนใช้นับจริง"]
            return "\n".join(s)

        def cap(self, c):
            p = self.eng.capture(self.z(), c)
            if p is None:
                self.main.toast("Set ROI and open video first", "error")
            self.refresh()

        def toggle_rec(self):
            if self.rec_btn.isChecked():
                if self.eng.frame is None or not cfg["zones"][self.z()].get("roi"):
                    self.rec_btn.setChecked(False)
                    self.main.toast("Set ROI and open video first", "error")
                    return
                lab = self.rec_cls.currentText()
                self.main.rec = dict(
                    zone=self.z(),
                    cls=None if lab.startswith("AUTO") else lab,
                    every=self.every.value(),
                    maxn=self.maxn.value(),
                    n=0,
                    k=0,
                )
                self.rec_btn.setText("■  Stop recording")
            else:
                self.main.rec = None
                self.rec_btn.setText("●  Record")

        def refresh(self):
            cnts = dataset_counts(self.z())
            for c, l in self.cnt_lbls.items():
                l.setText(str(cnts.get(c, 0)))
            if self.rec_btn.isChecked() and self.main.rec is None:
                self.rec_btn.setChecked(False)
                self.rec_btn.setText("●  Record")
            done = self.eng.poll_train()
            if done:
                zone, res = done
                self.train_btn.setEnabled(True)
                self.train_btn.setText("Train")
                if res.get("ok"):
                    self.out.setPlainText(self.fmt(res))
                    self.main.toast(f"{ZONE_INFO[zone]['title']} trained: {res['val_acc'] * 100:.1f}%", "ok")
                else:
                    self.out.setPlainText("Train failed: " + res.get("msg", ""))
                self.sync_mode()

        def train(self):
            cfg["svm_feature"] = self.kind.currentText()
            save_cfg(cfg)
            if self.eng.start_train(self.z(), self.kind.currentText()):
                self.train_btn.setEnabled(False)
                self.train_btn.setText("Training ...")
                self.out.setPlainText("Training ... (SVM grid search, ~2-20 s)")

        def set_mode(self, mode):
            if not self.eng.set_mode(self.z(), mode):
                self.sync_mode()

        def open_folder(self):
            d = os.path.join(core.DATA_DIR, self.z())
            os.makedirs(d, exist_ok=True)
            if os.name == "nt":
                os.startfile(d)
            else:
                self.main.toast(d, "info")

        def clear_data(self):
            import shutil
            shutil.rmtree(os.path.join(core.DATA_DIR, self.z()), ignore_errors=True)
            self.refresh()

        def closeEvent(self, e):
            self.main.rec = None
            super().closeEvent(e)

    # ================================================================== main window
    class Main(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(APP)
            self.resize(1600, 940)
            self.eng = Engine(cfg, self.toast)
            self.debug = False
            self.roi_edit = None
            self.rec = None
            self.train_dlg = None
            self._toast_until = 0

            root = QWidget()
            root.setObjectName("root")
            self.setCentralWidget(root)
            outer = QVBoxLayout(root)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)
            outer.addWidget(self._header())
            body = QHBoxLayout()
            body.setContentsMargins(18, 16, 18, 18)
            body.setSpacing(16)
            outer.addLayout(body, 1)
            body.addLayout(self._left(), 60)
            body.addLayout(self._right(), 40)
            self._shortcuts()
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(30)
            if cfg.get("source"):
                QTimer.singleShot(100, lambda: self.eng.open_source(cfg["source"]))

        def _header(self):
            h = QFrame()
            h.setObjectName("header")
            h.setFixedHeight(68)
            lay = QHBoxLayout(h)
            lay.setContentsMargins(24, 0, 20, 0)
            lay.setSpacing(14)
            logo = QLabel("AGC")
            logo.setStyleSheet(f"color:{P['primary']}; font-size:28px; font-weight:900; letter-spacing:1px;")
            sep = QFrame()
            sep.setFixedSize(1, 30)
            sep.setStyleSheet(f"background:{P['border']};")
            t = QLabel("Glass Packing Counter")
            t.setStyleSheet("font-size:22px; font-weight:700;")
            self.line_pill = pill()
            set_pill(self.line_pill, cfg["line_name"], P["primary"], P["primary_l"])
            for w in (logo, sep, t, self.line_pill):
                lay.addWidget(w)
            lay.addStretch(1)
            self.toast_lbl = pill()
            self.toast_lbl.hide()
            lay.addWidget(self.toast_lbl)
            self.src_pill, self.shift_pill = pill(), pill()
            self.clock = QLabel()
            self.clock.setStyleSheet("font-size:18px; font-weight:700;")
            for w in (self.src_pill, self.shift_pill, self.clock):
                lay.addWidget(w)
            lay.addSpacing(8)
            lay.addWidget(btn("Quit", "danger", "Q", self.close))
            return h

        def _left(self):
            v = QVBoxLayout()
            v.setSpacing(12)
            self.video = VideoView()
            self.video.clicked_norm.connect(self.roi_click)
            vc = card()
            vl = QVBoxLayout(vc)
            vl.setContentsMargins(8, 8, 8, 8)
            vl.addWidget(self.video)
            v.addWidget(vc, 1)

            bar = QHBoxLayout()
            bar.setSpacing(8)
            self.b_open = btn("Open Video", "primary", "O", self.open_video)
            self.b_cam = btn("Camera", "primary", "C", self.open_camera)
            self.b_pause = btn("Pause", None, "Space", self.toggle_pause)
            self.b_replay = btn("Replay", None, "L", self.replay)
            self.b_roi = btn("Set ROI   ", "teal", "R = Glass, 1/2/3 = Glass/Paper/Pallet")
            menu = QMenu(self)
            for i, z in enumerate(ZONE_ORDER, 1):
                a = QAction(f"●   ROI {i}  {ZONE_INFO[z]['title']}  —  {ZONE_INFO[z]['desc']}", self)
                a.triggered.connect(lambda _=False, z=z: self.start_roi(z))
                menu.addAction(a)
            menu.addSeparator()
            for z in ("paper", "pallet"):
                a = QAction(f"Remove ROI {ZONE_INFO[z]['title']}", self)
                a.triggered.connect(lambda _=False, z=z: self.eng.clear_roi(z))
                menu.addAction(a)
            self.b_roi.setMenu(menu)
            self.b_save_roi = btn("Save ROI", "teal", "", self.save_roi_preset)
            self.b_saved_roi = btn("Load ROI", "teal", "", self.choose_saved_roi)
            self.b_cp = btn("Calib Paper", "teal", "P (paper covered, ROI Glass)", lambda: self.eng.calib("paper"))
            self.b_cg = btn("Calib Glass", "teal", "G (glass placed, ROI Glass)", lambda: self.eng.calib("glass"))
            self.b_train = btn("Train SVM", "violet", "M", self.open_train)
            self.b_dbg = btn("Debug", None, "D", self.toggle_debug)
            self.b_dbg.setCheckable(True)
            self.b_snap = btn("Snapshot", None, "S", self.eng.snapshot)
            for b in (self.b_open, self.b_cam, self.b_pause, self.b_replay):
                bar.addWidget(b)
            bar.addSpacing(10)
            for b in (self.b_roi, self.b_save_roi, self.b_saved_roi, self.b_cp, self.b_cg, self.b_train):
                bar.addWidget(b)
            bar.addStretch(1)
            bar.addWidget(self.b_dbg)
            bar.addWidget(self.b_snap)
            v.addLayout(bar)

            row = QHBoxLayout()
            row.setSpacing(12)
            dc = card()
            dc.setFixedHeight(172)
            dl = QVBoxLayout(dc)
            dl.setContentsMargins(18, 12, 18, 12)
            dl.setSpacing(5)
            dl.addWidget(title("DETECTION"))
            r1 = QHBoxLayout()
            self.paper_lbl = QLabel("Glass ROI  paper ratio  –")
            self.paper_lbl.setStyleSheet("font-weight:600; font-size:12px;")
            self.th_lbl = QLabel()
            self.th_lbl.setObjectName("muted")
            r1.addWidget(self.paper_lbl)
            r1.addStretch(1)
            r1.addWidget(self.th_lbl)
            dl.addLayout(r1)
            self.paper_m = Meter()
            dl.addWidget(self.paper_m)
            g = QGridLayout()
            g.setVerticalSpacing(4)
            g.setHorizontalSpacing(10)
            self.zrow = {}
            for i, z in enumerate(ZONE_ORDER):
                dot = QLabel("●")
                dot.setStyleSheet(f"color:{ZC[z]}; font-size:16px;")
                name = QLabel(ZONE_INFO[z]["title"])
                name.setStyleSheet("font-weight:700;")
                st, md = pill(), pill()
                mot = QLabel("–")
                mot.setObjectName("muted")
                mot.setMinimumWidth(110)
                g.addWidget(dot, i, 0)
                g.addWidget(name, i, 1)
                g.addWidget(st, i, 2)
                g.addWidget(md, i, 3)
                g.addWidget(mot, i, 4)
                self.zrow[z] = (st, md, mot)
            g.setColumnStretch(5, 1)
            dl.addLayout(g)
            row.addWidget(dc, 11)

            ec = card()
            ec.setFixedHeight(172)
            el = QVBoxLayout(ec)
            el.setContentsMargins(18, 12, 18, 8)
            el.addWidget(title("RECENT EVENTS"))
            self.events = QListWidget()
            self.events.setFocusPolicy(Qt.NoFocus)
            el.addWidget(self.events, 1)
            row.addWidget(ec, 10)
            v.addLayout(row)
            return v

        def _right(self):
            v = QVBoxLayout()
            v.setSpacing(12)

            self.total_card = card()
            tl = QVBoxLayout(self.total_card)
            tl.setContentsMargins(22, 14, 22, 8)
            h = QHBoxLayout()
            h.addWidget(title("TOTAL GLASS PACKED TODAY"))
            h.addStretch(1)
            self.speed_pill = pill()
            h.addWidget(self.speed_pill)
            tl.addLayout(h)
            self.total_val = BigValue(0.92, QFont.Black)
            tl.addWidget(self.total_val, 1)
            u = QLabel("sheets")
            u.setObjectName("muted")
            u.setAlignment(Qt.AlignCenter)
            tl.addWidget(u)
            v.addWidget(self.total_card, 32)

            # zone mini counters
            zc = card()
            zl = QHBoxLayout(zc)
            zl.setContentsMargins(14, 10, 14, 10)
            zl.setSpacing(10)
            self.mini = {}
            for key, lab, col in (("paper", "PAPER USED", ZC["paper"]), ("pallet", "PALLET LOADS", ZC["pallet"]),
                                  ("check", "GLASS − PAPER", P["muted"])):
                w = QFrame()
                w.setStyleSheet(f"QFrame {{ background:{P['slate_l']}; border-radius:12px; }}")
                wl = QVBoxLayout(w)
                wl.setContentsMargins(10, 8, 10, 6)
                wl.setSpacing(0)
                t = QLabel(lab)
                t.setAlignment(Qt.AlignCenter)
                t.setStyleSheet(f"color:{col}; font-size:12px; font-weight:800; letter-spacing:1px; background:transparent;")
                val = BigValue(0.85, QFont.Black)
                sub = QLabel("")
                sub.setAlignment(Qt.AlignCenter)
                sub.setStyleSheet(f"color:{P['muted']}; font-size:11px; background:transparent;")
                wl.addWidget(t)
                wl.addWidget(val, 1)
                wl.addWidget(sub)
                zl.addWidget(w, 1)
                self.mini[key] = (val, sub)
            v.addWidget(zc, 17)

            basis_row = QHBoxLayout()
            basis_row.addWidget(QLabel("\u0e19\u0e31\u0e1a\u0e01\u0e23\u0e30\u0e08\u0e01\u0e40\u0e21\u0e37\u0e48\u0e2d"))
            self.count_basis = QComboBox()
            self.count_basis.addItem('Count when glass placed', True)
            self.count_basis.addItem('Count when paper covered', False)
            self.count_basis.setCurrentIndex(0 if cfg["zones"]["glass"].get("count_on_placement") else 1)
            self.count_basis.currentIndexChanged.connect(
                lambda: self.eng.set_count_basis(self.count_basis.currentData()))
            basis_row.addWidget(self.count_basis, 1)
            v.addLayout(basis_row)

            self.batch_card = card()
            bl = QVBoxLayout(self.batch_card)
            bl.setContentsMargins(22, 12, 22, 14)
            bl.setSpacing(6)
            h = QHBoxLayout()
            self.batch_title = title("BATCH  #1")
            h.addWidget(self.batch_title)
            h.addStretch(1)
            self.full_pill = pill()
            set_pill(self.full_pill, "FULL", "#FFFFFF", P["amber"])
            self.full_pill.hide()
            h.addWidget(self.full_pill)
            sz = QLabel("Batch size")
            sz.setObjectName("muted")
            h.addWidget(sz)
            self.seg = QButtonGroup(self)
            self.seg.setExclusive(True)
            for n in cfg.get("batch_options", [3, 5]):
                b = btn(str(n), "seg", f"Batch size {n}")
                b.setCheckable(True)
                b.setChecked(n == cfg.get("batch_target"))
                b.clicked.connect(lambda _=False, n=n: self.eng.set_batch_target(n))
                self.seg.addButton(b, n)
                h.addWidget(b)
            bl.addLayout(h)
            self.auto_batch = QCheckBox("Auto new batch when full")
            self.auto_batch.setChecked(cfg.get("auto_new_batch", True))
            self.auto_batch.toggled.connect(self.eng.set_auto_new_batch)
            bl.addWidget(self.auto_batch)
            self.batch_val = BigValue(0.9, QFont.Black)
            bl.addWidget(self.batch_val, 1)
            self.batch_bar = QProgressBar()
            self.batch_bar.setTextVisible(False)
            self.batch_bar.setFixedHeight(12)
            bl.addWidget(self.batch_bar)
            bb = QHBoxLayout()
            bb.setSpacing(8)
            bb.addWidget(btn("New Batch", "amber", "B", lambda: self.eng.cnt.new_batch()), 2)
            bb.addWidget(btn("−1", "big", "-", lambda: self.eng.cnt.manual(-1, self.eng.clock_time)), 1)
            bb.addWidget(btn("+1", "big", "+", lambda: self.eng.cnt.manual(+1, self.eng.clock_time)), 1)
            bl.addLayout(bb)
            v.addWidget(self.batch_card, 27)

            cc = card()
            cl = QVBoxLayout(cc)
            cl.setContentsMargins(22, 12, 22, 10)
            h = QHBoxLayout()
            h.addWidget(title("CYCLE TIME  (sec)"))
            h.addStretch(1)
            self.target_lbl = QLabel()
            self.target_lbl.setObjectName("muted")
            h.addWidget(self.target_lbl)
            cl.addLayout(h)
            sr = QHBoxLayout()
            self.s_run, self.s_last, self.s_avg = Stat("RUNNING", True), Stat("LAST"), Stat("AVG")
            for i, s in enumerate((self.s_run, self.s_last, self.s_avg)):
                if i:
                    ln = QFrame()
                    ln.setFixedWidth(1)
                    ln.setStyleSheet(f"background:{P['border']};")
                    sr.addWidget(ln)
                sr.addWidget(s, 1)
            cl.addLayout(sr, 1)
            self.cyc_foot = QLabel()
            self.cyc_foot.setStyleSheet(f"color:{P['muted']}; font-size:13px; font-weight:600;")
            cl.addWidget(self.cyc_foot)
            v.addWidget(cc, 24)

            # print-job count verification  (Screen Count / Print Count / MATCH-MISMATCH-HOLD)
            self.print_card, self.print_refresh = make_print_card(self, P, card, title, btn, pill, set_pill)
            v.addWidget(self.print_card, 20)

            rep = btn("Daily Report  (CSV)", "purple", "T", self.report)
            rep.setMinimumHeight(46)
            v.addWidget(rep)
            return v

        def _shortcuts(self):
            keys = {"O": self.open_video, "C": self.open_camera, "Space": self.toggle_pause,
                    "L": self.replay, "R": lambda: self.start_roi("glass"),
                    "Ctrl+1": lambda: self.start_roi("glass"), "Ctrl+2": lambda: self.start_roi("paper"),
                    "Ctrl+3": lambda: self.start_roi("pallet"),
                    "P": lambda: self.eng.calib("paper"), "G": lambda: self.eng.calib("glass"),
                    "M": self.open_train, "D": self.toggle_debug, "S": self.eng.snapshot,
                    "B": lambda: self.eng.cnt.new_batch(), "+": lambda: self.eng.cnt.manual(1, self.eng.clock_time),
                    "=": lambda: self.eng.cnt.manual(1, self.eng.clock_time),
                    "-": lambda: self.eng.cnt.manual(-1, self.eng.clock_time), "T": self.report, "Q": self.close}
            for n in cfg.get("batch_options", [3, 5]):
                if 0 <= n <= 9:
                    keys[str(n)] = (lambda n=n: self.eng.set_batch_target(n))
            for k, fn in keys.items():
                sc = QShortcut(QKeySequence(k), self)
                sc.activated.connect(lambda fn=fn: None if self.roi_edit is not None else fn())

        def keyPressEvent(self, e):
            if self.roi_edit is not None:
                z, pts = self.roi_edit
                k = e.key()
                if k in (Qt.Key_Return, Qt.Key_Enter) and len(pts) == 4:
                    self.eng.set_roi(z, pts)
                    self.end_roi()
                elif k == Qt.Key_Backspace and pts:
                    pts.pop()
                elif k == Qt.Key_Escape:
                    self.end_roi()
                return
            super().keyPressEvent(e)

        # ---------- actions
        def toast(self, text, kind="info"):
            print(text)
            fg, bg = {"ok": (P["green"], P["green_l"]), "error": (P["red"], P["red_l"])}.get(
                kind, (P["primary"], P["primary_l"]))
            set_pill(self.toast_lbl, text[:90], fg, bg)
            self.toast_lbl.show()
            self._toast_until = time.time() + 4

        def open_video(self):
            p, _ = QFileDialog.getOpenFileName(self, "Select video file", cfg.get("last_video_dir") or core.BASE,
                                               "Video (*.mp4 *.avi *.mkv *.mov *.wmv *.dav *.ts);;All (*.*)")
            if p:
                self.eng.open_source(p)

        def open_camera(self):
            s, ok = QInputDialog.getText(
                self, "Camera / CCTV",
                "USB camera:  0, 1, 2 ...\n"
                "Hikvision:  rtsp://user:pass@192.168.1.64:554/Streaming/Channels/101\n"
                "Dahua:  rtsp://user:pass@IP:554/cam/realmonitor?channel=1&subtype=0\n",
                text=cfg.get("last_camera", "0"))
            if ok and s.strip():
                self.eng.open_source(s.strip())

        def toggle_pause(self):
            g = self.eng.grab
            if g and g.is_file:
                g.paused = not g.paused


        def replay(self):
            g = self.eng.grab
            if g and g.is_file:
                self.eng.report([self.eng.cnt.day], open_file=False)
                self.eng.open_source(g.src)

        def save_roi_preset(self):
            default = os.path.basename(str(self.eng.cfg.get("source", "")))
            name, accepted = QInputDialog.getText(self, "Save ROI", "Preset name", text=default)
            name = name.strip()
            if not accepted or not name:
                return
            if name in self.eng.cfg.get("roi_presets", {}):
                answer = QMessageBox.question(self, "Save ROI", "Replace this saved preset?")
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self.eng.save_roi_preset(name)
            self.toast("ROI saved: " + name, "ok")

        def choose_saved_roi(self):
            profiles = self.eng.cfg.get("roi_presets", {})
            if not profiles:
                self.toast("No saved ROI. Use Save ROI first.", "info")
                return
            keys = list(profiles)
            selected, accepted = QInputDialog.getItem(
                self, "Load ROI", "Select saved preset", keys, 0, False)
            if accepted:
                if self.roi_edit is not None:
                    self.end_roi()
                self.eng.apply_saved_rois(selected)

        def toggle_debug(self):
            self.debug = not self.debug
            self.b_dbg.setChecked(self.debug)

        def start_roi(self, zone):
            if self.eng.frame is None:
                self.toast("Open video / camera first", "error")
                return
            self.roi_edit = (zone, [])
            self.video.setCursor(Qt.CrossCursor)
            g = self.eng.grab
            if g and g.is_file:
                g.paused = True
            self.setFocus()

        def end_roi(self):
            self.roi_edit = None
            self.video.setCursor(Qt.ArrowCursor)
            g = self.eng.grab
            if g and g.is_file:
                g.paused = False

        def roi_click(self, x, y):
            if self.roi_edit is not None and len(self.roi_edit[1]) < 4:
                self.roi_edit[1].append([x, y])

        def open_train(self):
            if self.train_dlg is None:
                self.train_dlg = TrainDialog(self)
            self.train_dlg.show()
            self.train_dlg.raise_()

        def report(self):
            d = ReportDialog(self)
            if d.exec() == QDialog.Accepted:
                cfg["open_report_after"] = d.open_chk.isChecked()
                save_cfg(cfg)
                self.eng.report(d.days())

        def _record(self, new_frame):
            r = self.rec
            if not r or not new_frame:
                return
            r["k"] += 1
            if r["k"] % r["every"]:
                return
            cls = r["cls"] or self.eng.auto_label(r["zone"])
            if cls and self.eng.capture(r["zone"], cls):
                r["n"] += 1
            if r["n"] >= r["maxn"]:
                self.rec = None
                self.toast(f"Recorded {r['n']} images", "ok")

        # ---------- refresh
        def tick(self):
            eng, cnt, now = self.eng, self.eng.cnt, time.time()
            selected_basis = 0 if cfg["zones"]["glass"].get("count_on_placement") else 1
            if self.count_basis.currentIndex() != selected_basis:
                self.count_basis.blockSignals(True)
                self.count_basis.setCurrentIndex(selected_basis)
                self.count_basis.blockSignals(False)
            fid0 = eng.last_fid
            if self.roi_edit is None:
                eng.step()
            self._record(eng.last_fid != fid0)
            if self.train_dlg is None or not self.train_dlg.isVisible():
                done = eng.poll_train()
                if done and done[1].get("ok"):
                    self.toast(f"{ZONE_INFO[done[0]]['title']} trained", "ok")
            g = eng.grab

            dt = datetime.now()
            self.clock.setText(dt.strftime("%d/%m/%Y   %H:%M:%S"))
            set_pill(self.shift_pill, f"Shift {shift_of(dt, cfg)}", P["text"], P["slate_l"])
            if g is None:
                set_pill(self.src_pill, "NO SOURCE", P["red"], P["red_l"])
            elif g.is_file:
                set_pill(self.src_pill, "VIDEO TEST", P["amber"], P["amber_l"])
            elif g.ok:
                set_pill(self.src_pill, "LIVE", P["green"], P["green_l"])
            else:
                set_pill(self.src_pill, "NO SIGNAL", P["red"], P["red_l"])
            if self.toast_lbl.isVisible() and now > self._toast_until:
                self.toast_lbl.hide()

            is_file = g is not None and g.is_file
            has = eng.frame is not None
            self.b_pause.setEnabled(is_file)
            self.b_replay.setEnabled(is_file)
            t = "Play" if is_file and g.paused else "Pause"
            if self.b_pause.text() != t:
                self.b_pause.setText(t)
            for b in (self.b_roi, self.b_cp, self.b_cg, self.b_snap):
                b.setEnabled(has)

            if is_file:
                now = eng.clock_time

            # video
            vv = self.video
            vv.set_frame(eng.frame)
            vv.zones = {z: (cfg["zones"][z].get("roi"), eng.m[z]["state"] if z in eng.m else "",
                            eng.m[z]["mode"] if z in eng.m else cfg["zones"][z]["mode"]) for z in ZONE_ORDER}
            vv.roi_edit = self.roi_edit
            if self.debug and eng.m:
                ims = []
                for z in ZONE_ORDER:
                    if z in eng.m:
                        a = eng.m[z]["roi"]
                        rgb = np.ascontiguousarray(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))
                        ims.append((z, QImage(rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1],
                                              QImage.Format_RGB888).copy()))
                if "glass" in eng.m:
                    mk = np.ascontiguousarray(cv2.cvtColor(eng.m["glass"]["mask"], cv2.COLOR_GRAY2RGB))
                    ims.append(("paper mask", QImage(mk.data, mk.shape[1], mk.shape[0], 3 * mk.shape[1],
                                                     QImage.Format_RGB888).copy()))
                vv.debug_imgs = ims
            else:
                vv.debug_imgs = None
            vv.rec = (f"REC  {ZONE_INFO[self.rec['zone']]['title']} : {self.rec['cls'] or 'AUTO'}  "
                      f"{self.rec['n']}/{self.rec['maxn']}") if self.rec else None
            if is_file:
                tag = "VIDEO END" if g.ended else ("PAUSED" if g.paused else "PLAYING")
                pos = f"{g.pos}/{g.nframes}" if g.nframes else str(g.pos)
                vv.status = f"{tag}    {os.path.basename(g.src)}    frame {pos}"
                vv.progress = min(1.0, g.pos / g.nframes) if g.nframes else None
            else:
                vv.status, vv.progress = "", None
            vv.update()

            # detection
            mg = eng.m.get("glass")
            if mg is not None:
                self.paper_lbl.setText(f"Glass ROI   paper ratio  {mg['paper']:.2f}")
                self.th_lbl.setText(f"hi {cfg['paper_hi']:.2f}   lo {cfg['paper_lo']:.2f}")
                self.paper_m.set(mg["paper"], "#C08A4B", [(cfg["paper_hi"], P["green"]),
                                                           (cfg["paper_lo"], P["amber"])])
            for z, (st, md, mot) in self.zrow.items():
                m = eng.m.get(z)
                if m is None:
                    set_pill(st, "NO ROI", P["dim"], P["slate_l"], 11)
                    set_pill(md, cfg["zones"][z]["mode"].upper(), P["dim"], P["slate_l"], 11)
                    mot.setText("–")
                    continue
                fg, bg = STATE_COL.get(m["state"], (P["muted"], P["slate_l"]))
                set_pill(st, m["state"], fg, bg, 11)
                if m["mode"] == "svm":
                    set_pill(md, "SVM", "#5B21B6", P["purple_l"], 11)
                else:
                    set_pill(md, "RULE", P["teal"], P["teal_l"], 11)
                mv = "moving" if m["moving"] else "stable"
                unit = "" if z == "glass" else "%"
                mot.setText(f"motion {m['motion']:.1f}{unit}  {mv}")

            # events
            evs = list(cnt.events)[:30]
            key = tuple(evs[:1]) + (len(evs),)
            if getattr(self, "_ev_key", None) != key:
                self._ev_key = key
                self.events.clear()
                colors = {"count": P["green"], "stop": P["red"], "warn": P["amber"], "manual": P["primary"],
                          "info": P["muted"], "paper": ZC["paper"], "pallet": ZC["pallet"]}
                for t_, txt, kind in evs:
                    it = QListWidgetItem(f"{t_}    {txt}")
                    it.setForeground(QColor(colors.get(kind, P["muted"])))
                    self.events.addItem(it)

            # total
            flash = max(0.0, 1 - (now - cnt.flash_t) / 0.8) if cnt.flash_t else 0.0
            self.total_val.set(f"{cnt.total:,}", P["green"])
            if flash > 0 or getattr(self, "_flash_on", False):
                self._flash_on = flash > 0
                self.total_card.setStyleSheet(
                    f"QFrame#card {{ border: 2px solid rgba(22,163,74,{int(flash * 255)}); "
                    f"background: rgba(220,252,231,{int(flash * 200)}); }}" if flash > 0 else "")
            set_pill(self.speed_pill, f"{cnt.speed(now):.0f} / min", P["primary"], P["primary_l"])

            # mini zone counters
            for z in ("paper", "pallet"):
                zcnt = cnt.zones[z]
                val, sub = self.mini[z]
                if z == "paper":
                    val.set(str(cnt.paper_used), ZC[z])
                    txt = "confirmed at table"
                else:
                    has_roi = bool(cfg["zones"][z].get("roi"))
                    available = has_roi or bool(cfg["zones"]["glass"].get("roi"))
                    val.set(str(zcnt.total) if available else "-", ZC[z] if available else P["dim"])
                    txt = ("removed from table" if not has_roi and available else
                           ("no ROI" if not available else
                            (f"last {zcnt.last_interval:.0f}s" if zcnt.last_interval else "")))
                if sub.text() != txt:
                    sub.setText(txt)
            val, sub = self.mini["check"]
            val.set(str(cnt.covered), P["green"])
            t2 = "confirmed at table"
            if sub.text() != t2:
                sub.setText(t2)

            # batch
            tgt = int(cfg.get("batch_target", 0) or 0)
            full = bool(tgt and cnt.batch >= tgt)
            self.batch_title.setText(f"BATCH  #{cnt.batch_no}")
            self.batch_val.set(str(cnt.batch), P["amber"] if full else P["text"], f"/ {tgt}" if tgt else "")
            self.batch_bar.setMaximum(max(1, tgt))
            self.batch_bar.setValue(min(cnt.batch, max(1, tgt)))
            if self.batch_bar.property("full") != full:
                self.batch_bar.setProperty("full", full)
                self.batch_bar.style().unpolish(self.batch_bar)
                self.batch_bar.style().polish(self.batch_bar)
                self.batch_card.setStyleSheet(
                    f"QFrame#card {{ border: 2px solid {P['amber']}; background:#FFFDF5; }}" if full else "")
            self.full_pill.setVisible(full)
            b = self.seg.button(tgt)
            if b and not b.isChecked():
                b.setChecked(True)

            # cycle
            tc = float(cfg["target_cycle_sec"])
            self.target_lbl.setText(f"Target {tc:g} s   ·   Stop > {cfg['stop_threshold_sec']:g} s")
            el = (now - cnt.last_count_t) if cnt.last_count_t else None
            if el is None:
                self.s_run.set("--", P["dim"])
            elif el > cfg["stop_threshold_sec"]:
                self.s_run.set(f"{el:.0f}", P["red"], "STOPPED", P["red"])
            else:
                self.s_run.set(f"{el:.1f}", P["green"] if el <= tc else P["amber"])
            lc = cnt.last_cycle
            if lc is None:
                self.s_last.set("--", P["dim"])
            else:
                self.s_last.set(f"{lc:.1f}", P["red"] if cnt.last_status == "STOP"
                                else (P["green"] if lc <= tc else P["amber"]))
            avg = cnt.avg_cycle()
            self.s_avg.set(f"{avg:.1f}" if avg else "--", P["text"] if avg else P["dim"])
            mn = f"{min(cnt.cycles):.1f}" if cnt.cycles else "--"
            mx = f"{max(cnt.cycles):.1f}" if cnt.cycles else "--"
            stop_c = P["red"] if cnt.stop_count else P["muted"]
            sp = "&nbsp;" * 5
            self.cyc_foot.setText(f"Min {mn}{sp}Max {mx}{sp}<span style='color:{stop_c}'>Stop "
                                  f"{cnt.stop_count}x&nbsp;&nbsp;{fmt_sec(cnt.stop_sec)}</span>")

            # print check  (อ่าน cnt ปัจจุบัน + พิมพ์ PDF ที่ผ่านใน main thread)
            try:
                self.print_refresh()
            except Exception as e:
                print(f"[print_verify] ui error: {e}")

        def closeEvent(self, e):
            self.timer.stop()
            self.eng.shutdown()
            super().closeEvent(e)

    w = Main()
    w.show()
    return app, w
