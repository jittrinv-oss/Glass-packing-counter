# -*- coding: utf-8 -*-
"""การ์ด PRINT CHECK บนหน้าจอหลัก  +  พิมพ์ PDF ที่ผ่านการตรวจ (ต้องทำใน Qt main thread)"""
import os

import print_count_verify as pcv


def render_pdf_pages(data, dpi):
    """PDF bytes -> list[QImage]"""
    import pypdfium2 as pdfium
    from PySide6.QtGui import QImage
    doc = pdfium.PdfDocument(data)
    try:
        out = []
        for i in range(len(doc)):
            pil = doc[i].render(scale=dpi / 72.0).to_pil().convert("RGB")
            w, h = pil.size
            out.append(QImage(pil.tobytes(), w, h, 3 * w, QImage.Format_RGB888).copy())
        return out
    finally:
        doc.close()


def print_pdf_qt(data, printer_name, dpi=300):
    """พิมพ์ PDF bytes ไปเครื่องพิมพ์ Windows ผ่าน QPrinter (main thread)  คืนชื่อเครื่องพิมพ์ที่ใช้"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter
    from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
    names = QPrinterInfo.availablePrinterNames()
    name = printer_name or next((n for n in names if "ricoh" in n.lower()), "") or \
        QPrinterInfo.defaultPrinter().printerName()
    if not name:
        raise RuntimeError("no printer found")
    pr = QPrinter(QPrinter.HighResolution)
    pr.setPrinterName(name)
    pr.setFullPage(True)
    imgs = render_pdf_pages(data, dpi)
    painter = QPainter()
    if not painter.begin(pr):
        raise RuntimeError(f"cannot open printer {name}")
    try:
        for i, img in enumerate(imgs):
            if i:
                pr.newPage()
            page = QRectF(pr.pageRect(QPrinter.DevicePixel))
            s = min(page.width() / img.width(), page.height() / img.height())
            w, h = img.width() * s, img.height() * s
            painter.drawImage(QRectF(page.x() + (page.width() - w) / 2, page.y(), w, h), img)
    finally:
        painter.end()
    return name


def make_print_card(main, P, card, title, btn, pill, set_pill):
    """คืน (widget, refresh_fn)   เรียก refresh_fn() ทุก tick"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QMessageBox, QVBoxLayout

    gate = main.eng.print_gate
    w = card()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(22, 10, 22, 10)
    lay.setSpacing(4)
    head = QHBoxLayout()
    head.addWidget(title("PRINT CHECK"))
    head.addStretch(1)
    mode_pill, held_pill, status_pill = pill(), pill(), pill()
    for p_ in (mode_pill, held_pill, status_pill):
        head.addWidget(p_)
    lay.addLayout(head)

    g = QGridLayout()
    g.setHorizontalSpacing(12)
    vals = {}
    for col, (key, text) in enumerate((("screen", "SCREEN COUNT"), ("print", "PRINT COUNT"))):
        lab = QLabel(text)
        lab.setAlignment(Qt.AlignCenter)
        lab.setStyleSheet(f"color:{P['muted']}; font-size:11px; font-weight:800; letter-spacing:1px;")
        val = QLabel("–")
        val.setAlignment(Qt.AlignCenter)
        g.addWidget(lab, 0, col)
        g.addWidget(val, 1, col)
        vals[key] = val
    lay.addLayout(g)
    info = QLabel("")
    info.setWordWrap(True)
    info.setStyleSheet(f"color:{P['muted']}; font-size:11px;")
    lay.addWidget(info)

    row = QHBoxLayout()
    row.setSpacing(6)

    def recheck():
        if not gate.recheck():
            main.toast("No held print job", "info")

    def release():
        jobs = gate.held_jobs()
        if not jobs:
            return
        r = jobs[-1]
        msg = (f"Release this print job WITHOUT matching?\n\nScreen count : {r.screen_count}\n"
               f"Print count  : {r.print_count}\nStatus       : {r.status}\nReason       : {r.reason}\n"
               f"Source       : {r.source}")
        if QMessageBox.question(main, "Release print job", msg) == QMessageBox.StandardButton.Yes:
            gate.release(r.job_id, operator=main.eng.cfg.get("line_name", ""))

    def discard():
        gate.discard()

    b_re = btn("Re-check", "teal", "ตรวจใหม่ด้วยเลขบนจอปัจจุบัน", recheck)
    b_rel = btn("Release", "amber", "ปล่อยงานที่ถูกพัก (ผู้ควบคุมยืนยัน)", release)
    b_dis = btn("Discard", "danger", "ทิ้งงานที่ถูกพัก", discard)
    for b in (b_re, b_rel, b_dis):
        row.addWidget(b, 1)
    lay.addLayout(row)

    colors = {"MATCH": (P["green"], P["green_l"]), "RELEASED": (P["amber"], P["amber_l"]),
              "MISMATCH": (P["red"], P["red_l"]), "HOLD": (P["amber"], P["amber_l"]),
              "FORWARD_ERROR": (P["red"], P["red_l"]), "DISCARDED": (P["muted"], P["slate_l"])}
    cache = {}

    def big(lbl, text, color):
        ss = f"font-size:30px; font-weight:900; color:{color};"
        if cache.get(id(lbl)) != (text, ss):
            cache[id(lbl)] = (text, ss)
            lbl.setText(text)
            lbl.setStyleSheet(ss)

    def drain_pdf_queue():
        fw = gate.forward_fn
        if not isinstance(fw, pcv.QueuedPdfPrinter):
            return
        while not fw.q.empty():
            data, meta = fw.q.get_nowait()
            ref = next((r for r in reversed(gate.history) if r.job_id == meta.get("job_id")), gate.last)
            try:
                name = print_pdf_qt(data, gate.pcfg.get("printer_name", ""), int(gate.pcfg.get("pdf_render_dpi", 300)))
                if ref:
                    gate.record_action(ref, "PRINTED", f"printed to {name}")
                main.toast(f"Printed: {meta.get('source', '')}", "ok")
            except Exception as e:
                if ref:
                    gate.record_action(ref, "PRINT_ERROR", str(e))
                main.toast(f"Print error: {e}", "error")

    def refresh():
        drain_pdf_queue()
        s = gate.snapshot()
        last = s["last"]
        if s["error"]:
            set_pill(mode_pill, "ERROR", P["red"], P["red_l"], 11)
        elif s["test_mode"]:
            set_pill(mode_pill, "TEST", P["amber"], P["amber_l"], 11)
        else:
            set_pill(mode_pill, "LIVE", P["green"], P["green_l"], 11)
        if not s["enabled"]:
            set_pill(status_pill, "OFF", P["dim"], P["slate_l"], 12)
        elif last is None:
            set_pill(status_pill, "WAITING", P["muted"], P["slate_l"], 12)
        else:
            fg, bg = colors.get(last.status, (P["muted"], P["slate_l"]))
            set_pill(status_pill, last.status, fg, bg, 12)
        n = s["held"]
        set_pill(held_pill, f"HELD {n}", P["red"] if n else P["dim"], P["red_l"] if n else P["slate_l"], 11)
        sc = s["screen_count"]
        big(vals["screen"], "–" if sc is None else str(sc), P["text"] if sc is not None else P["dim"])
        if last is None:
            big(vals["print"], "–", P["dim"])
            txt = (f"ERROR: {s['error']}" if s["error"] else
                   f"waiting print job  ·  transport: {s['transport']}")
        else:
            ok = last.print_count is not None and last.print_count == last.screen_count
            big(vals["print"], "–" if last.print_count is None else str(last.print_count),
                P["green"] if ok else (P["red"] if last.print_count is not None else P["dim"]))
            txt = f"{last.time[11:]}  {last.action}  ·  {last.reason}"
            if last.snippet:
                txt += f"\n“{last.snippet}”"
        if info.text() != txt:
            info.setText(txt)
        b_rel.setEnabled(n > 0 and gate.pcfg.get("allow_operator_release", True))
        b_dis.setEnabled(n > 0)
        b_re.setEnabled(n > 0)
        gate.on_screen_change()

    refresh()
    return w, refresh
