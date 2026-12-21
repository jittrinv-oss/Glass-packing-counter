# -*- coding: utf-8 -*-
"""
print_popup.py - หน้าต่าง Pop-up บนจอ Raspberry Pi (โปรแกรมนับ + Print Gate อยู่ในเครื่องเดียว)
  MISMATCH / HOLD / FORWARD_ERROR -> เด้งค้างบนจอ (สีแดง/เหลือง) จนกว่าจะ Re-check / Release / Discard
  MATCH                           -> เด้งสีเขียว แล้วปิดเองใน match_close_sec วินาที (ปิดได้ใน config)
config.json -> print_verify -> popup
"""
ALERT = ("MISMATCH", "HOLD", "FORWARD_ERROR", "PRINT_ERROR")
OK = ("MATCH", "RELEASED", "PRINTED")
DEFAULT_POPUP = {"enabled": True, "on_match": True, "match_close_sec": 3, "beep": True,
                 "fullscreen": False, "always_on_top": True}


def popup_cfg(pcfg):
    c = dict(DEFAULT_POPUP)
    c.update((pcfg or {}).get("popup") or {})
    return c


def decide(pc, last, held, prev_seq, seq):
    """คืน 'alert' | 'match' | 'close' | None   (logic ล้วน ทดสอบได้โดยไม่ต้องมีจอ)"""
    if not pc.get("enabled", True) or last is None or seq == prev_seq:
        return None
    if held:                                   # ยังมีงานถูกพัก -> ต้องเตือนค้างไว้
        return "alert"
    if last.status in ALERT:
        return "alert"
    if last.status in OK:
        return "match" if pc.get("on_match", True) else "close"
    return "close"                             # DISCARDED ฯลฯ และไม่มีงานค้าง


class PrintPopup:
    def __init__(self, main, gate, P):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
        self.main, self.gate, self.P = main, gate, P
        self.pc = popup_cfg(gate.pcfg)
        self.prev_seq = gate.snapshot().get("seq")
        self.token = 0
        self.job_id = None
        d = self.dlg = QDialog(main)
        d.setWindowTitle("PRINT CHECK")
        flags = Qt.Dialog | Qt.WindowTitleHint | Qt.CustomizeWindowHint
        if self.pc.get("always_on_top", True):
            flags |= Qt.WindowStaysOnTopHint
        d.setWindowFlags(flags)
        d.setModal(False)                          # ไม่บล็อกการนับ
        v = QVBoxLayout(d)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(10)
        self.head = QLabel()
        self.head.setAlignment(Qt.AlignCenter)
        v.addWidget(self.head)
        row = QHBoxLayout()
        self.vals = {}
        for key, text in (("screen", "SCREEN COUNT"), ("print", "PRINT COUNT")):
            col = QVBoxLayout()
            t = QLabel(text)
            t.setAlignment(Qt.AlignCenter)
            t.setStyleSheet(f"color:{P['muted']}; font-size:16px; font-weight:800;")
            val = QLabel("-")
            val.setAlignment(Qt.AlignCenter)
            col.addWidget(t)
            col.addWidget(val)
            row.addLayout(col, 1)
            self.vals[key] = val
        v.addLayout(row, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setAlignment(Qt.AlignCenter)
        self.info.setStyleSheet(f"color:{P['text']}; font-size:15px;")
        v.addWidget(self.info)
        b = QHBoxLayout()
        b.setSpacing(10)
        self.btns = {}
        for key, text in (("recheck", "Re-check"), ("release", "Release"), ("discard", "Discard"), ("close", "ปิด")):
            x = QPushButton(text)
            x.setMinimumHeight(64)                 # ปุ่มใหญ่ กดด้วยนิ้วบนจอสัมผัสได้
            x.setStyleSheet("font-size:20px; font-weight:800;")
            x.clicked.connect(getattr(self, "_" + key))
            b.addWidget(x, 1)
            self.btns[key] = x
        v.addLayout(b)
        scr = main.screen().availableGeometry() if main.screen() else None
        if scr:
            d.resize(min(760, int(scr.width() * 0.9)), min(440, int(scr.height() * 0.85)))

    # ------------------------------------------------------------ actions
    def _recheck(self):
        if not self.gate.recheck(self.job_id):
            self.dlg.hide()

    def _confirm(self, title, text):
        from PySide6.QtWidgets import QMessageBox
        m = QMessageBox(QMessageBox.Warning, title, text, QMessageBox.Yes | QMessageBox.No, self.dlg)
        m.setStyleSheet("QLabel{font-size:18px;} QPushButton{font-size:18px; min-height:48px; min-width:120px;}")
        return m.exec() == QMessageBox.Yes

    def _release(self):
        r = self._held()
        if r and self._confirm("Release", f"ปล่อยพิมพ์ทั้งที่ไม่ตรง?\n\nจอ {r.screen_count}  /  ฉลาก {r.print_count}\n{r.reason}"):
            self.gate.release(r.job_id, operator=str(self.main.eng.cfg.get("line_name", "")))

    def _discard(self):
        r = self._held()
        if r and self._confirm("Discard", f"ทิ้งงานพิมพ์นี้?\n\nฉลาก {r.print_count}  ({r.source})"):
            self.gate.discard(r.job_id, operator=str(self.main.eng.cfg.get("line_name", "")))

    def _close(self):
        self.dlg.hide()

    def _held(self):
        jobs = self.gate.held_jobs()
        if not jobs:
            return None
        return next((j for j in jobs if j.job_id == self.job_id), jobs[-1])

    # ------------------------------------------------------------ view
    def _fill(self, r, fg, bg, title):
        P = self.P
        self.dlg.setStyleSheet(f"QDialog{{background:{bg};}}")
        self.head.setText(title)
        self.head.setStyleSheet(f"color:{fg}; font-size:34px; font-weight:900;")
        ok = r.print_count is not None and r.print_count == r.screen_count
        for key, v in (("screen", r.screen_count), ("print", r.print_count)):
            col = P["text"] if key == "screen" else (P["green"] if ok else P["red"])
            self.vals[key].setText("-" if v is None else str(v))
            self.vals[key].setStyleSheet(f"font-size:72px; font-weight:900; color:{col};")
        n = len(self.gate.held_jobs())
        txt = f"{r.time[11:]}   {r.reason}"
        if r.snippet:
            txt += f"\n\u201c{r.snippet}\u201d"
        if n:
            txt += f"\nงานที่ถูกพัก: {n}"
        self.info.setText(txt)

    def _show(self):
        if self.pc.get("fullscreen"):
            self.dlg.showFullScreen()
        else:
            self.dlg.show()
        self.dlg.raise_()
        self.dlg.activateWindow()

    def update(self, s):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        seq = s.get("seq")
        act = decide(self.pc, s.get("last"), s.get("held", 0), self.prev_seq, seq)
        self.prev_seq = seq
        if act is None:
            return
        P = self.P
        self.token += 1
        if act == "alert":
            r = self._held() or s["last"]
            self.job_id = r.job_id
            mism = r.status == "MISMATCH"
            self._fill(r, P["red"] if mism else P["amber"], P["red_l"] if mism else P["amber_l"],
                       {"MISMATCH": "จำนวนไม่ตรง - หยุดพิมพ์", "HOLD": "อ่านจำนวนไม่ได้ - หยุดพิมพ์",
                        "FORWARD_ERROR": "ส่งเครื่องพิมพ์ไม่สำเร็จ"}.get(r.status, r.status))
            for k in ("recheck", "release", "discard"):
                self.btns[k].show()
            self.btns["release"].setEnabled(bool(self.gate.pcfg.get("allow_operator_release", True)))
            self._show()
            if self.pc.get("beep", True):
                QApplication.beep()
        elif act == "match":
            self.job_id = None
            self._fill(s["last"], P["green"], P["green_l"], "MATCH - กำลังพิมพ์" if not self.gate.pcfg.get("test_mode")
                       else "MATCH (TEST - ไม่พิมพ์จริง)")
            for k in ("recheck", "release", "discard"):
                self.btns[k].hide()
            self._show()
            tok = self.token
            QTimer.singleShot(int(float(self.pc.get("match_close_sec", 3)) * 1000),
                              lambda: self.dlg.hide() if self.token == tok else None)
        else:
            self.job_id = None
            self.dlg.hide()
