# -*- coding: utf-8 -*-
"""
print_count_verify.py  (rev 4  - PCL / Pi USB OTG gate)  -  ตรวจจำนวนในงานพิมพ์ เทียบกับจำนวนบนจอ ก่อนปล่อยให้เครื่องพิมพ์

    print data (bytes: PDF / PCL / PS / ZPL / text)
        └─► PrintCountParser.extract()  ──► print_count ─┐
    screen_count_fn() ──► normalize_count() ──► screen_count ─┤
                                                           ▼
                         PrintGate.decide()   MATCH    -> allow_print=True  -> forward ไปเครื่องพิมพ์
                                              MISMATCH -> allow_print=False -> พักงาน
                                              HOLD     -> allow_print=False -> พักงาน (หาเลขไม่ได้ / ไม่ถูกต้อง)
    ผู้ควบคุม: recheck() / release() (override) / discard()
    Log: logs/print_verify_YYYYMMDD.csv + console

Transport  (config.json -> "print_verify" -> "transport")
    "pdf_watch": เฝ้าโฟลเดอร์ (Downloads) หา PDF ฉลากใหม่   <- ทดสอบแล้วว่าอ่านเลข PCS ได้
    "network"  : เปิด port 9100 รับงาน RAW ทาง LAN แล้วส่งต่อ printer_host:printer_port
    "folder"   : ไฟล์งานพิมพ์ (.prn ...) ใน inbox
    "gadget"   : Raspberry Pi USB OTG printer gadget  /dev/g_printer0  ->  tcp://<printer>:9100 | /dev/usb/lp0
                 (คอมเห็น Pi เป็นเครื่องพิมพ์ USB, Pi อ่าน PCL ก่อนส่งต่อ)
    "remote"   : (ฝั่งโปรแกรมนับ) แสดงผล/สั่ง Re-check-Release-Discard ของ Pi gate ผ่าน HTTP
    "none"     : โปรแกรมอื่นเรียก gate.submit(data) เอง

CLI:  python print_count_verify.py --file label.pdf --screen 30
"""
import argparse
import copy
import csv
import fnmatch
import hashlib
import io
import json
import os
import queue
import re
import socket
import threading
import time
import struct
import subprocess
import tempfile
import uuid
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import dataclass, field, asdict
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
MATCH, MISMATCH, HOLD = "MATCH", "MISMATCH", "HOLD"
RELEASED, DISCARDED, FORWARD_ERROR = "RELEASED", "DISCARDED", "FORWARD_ERROR"

DEFAULT_PRINT_CFG = {
    "enabled": True,
    "screen_count_source": "auto",          # auto | batch | last_batch | total
    "transport": "pdf_watch",               # pdf_watch | network | folder | gadget | none
    "test_mode": True,                      # True = ไม่ส่งเครื่องพิมพ์จริง (เขียนไฟล์ลง print_spool/out)
    "printer_name": "",                     # ชื่อเครื่องพิมพ์ Windows สำหรับพิมพ์ PDF (ว่าง = ตัวที่มีคำว่า Ricoh / default)
    "pdf_render_dpi": 300,
    "pdf_watch": {
        "dir": "~/Downloads",
        "patterns": ["*Kanban*ControlCard*.pdf"],
        "poll_sec": 1.0,
        "settle_sec": 1.0,
        "only_new": True,
    },
    "network": {
        "listen_host": "0.0.0.0", "listen_port": 9100,
        "printer_host": "172.18.73.2", "printer_port": 9100,
        "recv_idle_sec": 10.0, "connect_timeout_sec": 8.0,
        "max_job_bytes": 200000000, "allowed_clients": [],
    },
    "folder": {
        "inbox": "print_spool/in", "outbox": "print_spool/out",
        "patterns": ["*.prn", "*.txt", "*.zpl", "*.pcl", "*.ps", "*.pdf", "*.bin"],
        "poll_sec": 0.5, "settle_sec": 0.6,
    },
    "gadget": {
        "input": "/dev/g_printer0",
        "output": "tcp://172.18.73.2:9100",   # IP เครื่อง Ricoh ตรง (RAW 9100) หรือ "/dev/usb/lp0" ถ้าต่อ USB
        "job_idle_sec": 3.0,                  # ไม่มีข้อมูลเกินนี้ = จบงาน (กรณีไม่มี PJL EOJ)
        "end_on_pjl_eoj": True,               # จบงานทันทีเมื่อเจอ  @PJL EOJ ... UEL
        "max_job_bytes": 200000000,
        "set_printer_status": True,           # ตอบคอมว่า printer online / no error
        "reopen_sec": 2.0,
    },
    "screen_count_url": "",                   # (Pi) http://<PC โปรแกรมนับ>:8765/count
    "screen_count_token": "",
    "screen_count_timeout_sec": 2.0,
    "count_server": {"enabled": False, "host": "0.0.0.0", "port": 8765, "token": ""},   # (PC) ให้ Pi อ่านเลขบนจอ
    "remote_gate": {"url": "http://raspberrypi.local:8080", "token": "", "poll_sec": 1.0},  # (PC) transport=remote
    "api": {"enabled": True, "host": "0.0.0.0", "port": 8080, "token": "", "allowed_clients": []},  # (Pi) web/API
    "pclxl_text": True,                       # อ่าน TextData จาก PCL XL (PCL6)
    "pclxl_raw_scan": False,                  # สแกน byte ดิบของ PCL XL ด้วย (ปิดไว้ กันเลขขยะจาก binary)
    "external_text": {                        # ใช้เมื่ออ่านเลขจาก byte ตรง ๆ ไม่ได้ (ต้องติดตั้ง GhostPCL / tesseract เอง)
        "enabled": False,
        "timeout_sec": 40,
        "commands": [
            {"name": "gpcl6_txt", "out": "txt",
             "cmd": ["gpcl6", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=txtwrite",
                     "-sOutputFile={out}", "{in}"]},
            {"name": "gpcl6_ocr", "out": "png",
             "cmd": ["gpcl6", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pnggray", "-r300",
                     "-sOutputFile={out}", "{in}"],
             "ocr": ["tesseract", "{img}", "stdout", "--psm", "6"]},
        ],
    },
    "capture_raw": False,                     # เก็บ print data ดิบทุกงานไว้วิเคราะห์ (captures/)
    "capture_dir": "captures",
    "hold_dir": "print_spool/hold",
    "out_dir": "print_spool/out",
    "decode": {"encodings": ["utf-8", "cp874", "latin-1"], "strip_control": True, "max_scan_bytes": 20000000},
    "rules": [
        {"name": "number_PCS", "type": "regex", "enabled": True, "group": 1,
         "pattern": "(?i)(?<![0-9.,])([0-9][0-9,]{0,6})\\s*(?:PCS|PC\\.|แผ่น)(?![A-Za-z])"},
        {"name": "qty_keyword", "type": "regex", "enabled": True, "group": 1,
         "pattern": "(?i)(?:\\bQ'?TY\\b|\\bQUANTITY\\b|จำนวน)\\s*[:=#]?\\s*([0-9][0-9,]{0,6})"},
        {"name": "zpl_field_qty", "type": "regex", "enabled": True, "group": 1,
         "pattern": "(?i)\\^FD[^\\^]{0,20}?(?:Q'?TY|QUANTITY)[^0-9\\^]{0,5}([0-9][0-9,]{0,6})"},
        {"name": "keyword_near", "type": "keyword", "enabled": True,
         "keywords": ["QTY", "Q'TY", "QUANTITY", "จำนวน"], "window": 40},
    ],
    "match_policy": "consistent",
    "min_count": 1,
    "max_count": 100000,
    "fallback": "hold",
    "allow_operator_release": True,
    "auto_release_on_match": False,
    "snippet_chars": 60,
    "log_dir": "logs",
}


def _deep_merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_print_cfg(cfg=None):
    """cfg = dict ทั้งไฟล์ config.json / dict section / path  -> section print_verify ที่เติม default แล้ว"""
    if isinstance(cfg, str):
        with open(cfg, encoding="utf-8") as f:
            cfg = json.load(f)
    cfg = cfg or {}
    if "print_verify" in cfg:
        pv = cfg["print_verify"]
    else:                                       # dict ที่ส่งมาเป็น section เอง (มี key ของ print_verify)
        pv = cfg if any(k in DEFAULT_PRINT_CFG for k in cfg) else {}
    return _deep_merge(DEFAULT_PRINT_CFG, pv)


def _abs(path):
    path = os.path.expanduser(path)
    return path if os.path.isabs(path) else os.path.join(BASE, path)


_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙０１２３４５６７８９", "01234567890123456789")
_PCL_ESC = re.compile(rb"\x1b[\x21-\x2f][\x60-\x7e](?:[-+0-9.]*[\x60-\x7e])*[-+0-9.]*[\x40-\x5e]"
                      rb"|\x1b[\x21-\x2f]?[\x30-\x7e]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize_count(value, min_count=None, max_count=None):
    """แปลงเป็น int  คืน (int | None, reason)  - ไม่ raise"""
    if value is None:
        return None, "empty"
    if isinstance(value, bool):
        return None, "bool not allowed"
    if isinstance(value, int):
        n = value
    else:
        s = str(value).translate(_THAI_DIGITS).strip().replace(",", "").replace(" ", "")
        if not s:
            return None, "empty"
        try:
            f = float(s)
        except ValueError:
            return None, f"not a number: {str(value)[:20]!r}"
        if f != f or f in (float("inf"), float("-inf")):
            return None, "not finite"
        if abs(f - round(f)) > 1e-9:
            return None, f"not integer: {s}"
        n = int(round(f))
    if min_count is not None and n < min_count:
        return None, f"below min ({n} < {min_count})"
    if max_count is not None and n > max_count:
        return None, f"above max ({n} > {max_count})"
    return n, "ok"


def clean_snippet(text, n=60):
    return re.sub(r"\s+", " ", _CTRL.sub(" ", text or "")).strip()[:n]


def detect_format(data):
    head = bytes(data[:4096])
    up = head.upper()
    if head.lstrip().startswith(b"%PDF"):
        return "PDF"
    if re.search(rb"@PJL ENTER LANGUAGE\s*=\s*PCLXL", up) or b") HP-PCL XL" in up or b"( HP-PCL XL" in up:
        return "PCL-XL"
    if re.search(rb"@PJL ENTER LANGUAGE\s*=\s*POSTSCRIPT", up) or b"%!PS" in head or head.lstrip().startswith(b"%!"):
        return "PostScript"
    if b"^XA" in up:
        return "ZPL"
    if re.search(rb"@PJL ENTER LANGUAGE\s*=\s*PCL\b", up) or head.startswith(b"\x1bE") or b"\x1b&l" in head:
        return "PCL5"
    if b"@PJL" in up:
        return "PJL"
    printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in head)
    return "TEXT" if head and printable / len(head) > 0.9 else "BINARY"


def pdf_bytes_to_text(data):
    try:
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    except ImportError:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(data)
        try:
            return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
        finally:
            doc.close()


# ================================================================ PCL XL (PCL6) text
_XL_SCALAR = {0xC0: 1, 0xC1: 2, 0xC2: 4, 0xC3: 2, 0xC4: 4, 0xC5: 4, 0xD0: 2, 0xD1: 4, 0xD2: 8, 0xD3: 4,
              0xD4: 8, 0xD5: 8, 0xE0: 4, 0xE1: 8, 0xE2: 16, 0xE3: 8, 0xE4: 16, 0xE5: 16}
_XL_FMT = {0xC0: "B", 0xC1: "H", 0xC2: "I", 0xC3: "h", 0xC4: "i", 0xC5: "f"}
_XL_ARRAY = {0xC8: 0xC0, 0xC9: 0xC1, 0xCA: 0xC2, 0xCB: 0xC3, 0xCC: 0xC4, 0xCD: 0xC5}
XL_SETFONT, XL_TEXT, XL_TEXTPATH = 0x6F, 0xA8, 0xA9
XL_ATTR_FONTNAME, XL_ATTR_TEXTDATA = 0xA8, 0xAB
_XL_HDR = re.compile(rb"[()] HP-PCL XL;[^\n]*\n")


def pclxl_ops(data, start, little=True):
    """tokenizer แบบทนข้อมูลเสีย: yield (opcode, {attr_id: value})  หยุดเมื่อเจอ ESC (UEL) / tag ไม่รู้จัก"""
    e, i, n = ("<" if little else ">"), start, len(data)
    attrs, val = {}, None
    try:
        while i < n:
            t = data[i]
            if t == 0x1B:
                return
            i += 1
            if t in _XL_SCALAR:
                sz = _XL_SCALAR[t]
                raw = data[i:i + sz]
                i += sz
                val = struct.unpack(e + _XL_FMT[t], raw)[0] if t in _XL_FMT and len(raw) == sz else raw
            elif t in _XL_ARRAY:
                lt = data[i]
                i += 1
                if lt == 0xC0:
                    cnt = data[i]
                    i += 1
                elif lt == 0xC1:
                    cnt = struct.unpack(e + "H", data[i:i + 2])[0]
                    i += 2
                elif lt == 0xC2:
                    cnt = struct.unpack(e + "I", data[i:i + 4])[0]
                    i += 4
                else:
                    return
                et = _XL_ARRAY[t]
                el = _XL_SCALAR[et]
                raw = data[i:i + cnt * el]
                i += cnt * el
                if el == 1:
                    val = bytes(raw)
                else:
                    k = len(raw) // el
                    val = list(struct.unpack(e + _XL_FMT[et] * k, raw[:k * el]))
            elif t == 0xF8:
                attrs[data[i]] = val
                i += 1
                val = None
            elif t == 0xF9:
                attrs[struct.unpack(e + "H", data[i:i + 2])[0]] = val
                i += 2
                val = None
            elif t == 0xFA:                                   # embedded data (uint32 length)
                i += 4 + struct.unpack(e + "I", data[i:i + 4])[0]
            elif t == 0xFB:                                   # embedded data (ubyte length)
                i += 1 + data[i]
            elif 0x41 <= t <= 0xBF:
                yield t, attrs
                attrs, val = {}, None
            elif t in (0x00, 0x09, 0x0A, 0x0D, 0x20):
                continue
            else:
                return
    except (IndexError, struct.error):
        return


def _xl_str(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).decode("latin-1")
    if isinstance(v, list):
        return "".join(chr(c) if 0 < c < 0x110000 else " " for c in v)
    return ""


def pclxl_text_runs(data):
    """[(font, text), ...] จาก operator Text/TextPath ทุก stream ในงาน"""
    data = bytes(data or b"")
    out, font = [], ""
    for m in _XL_HDR.finditer(data):
        for op, a in pclxl_ops(data, m.end(), m.group(0)[:1] == b")"):
            if op == XL_SETFONT and XL_ATTR_FONTNAME in a:
                font = _xl_str(a[XL_ATTR_FONTNAME]).strip("\x00 ")
            elif op in (XL_TEXT, XL_TEXTPATH) and XL_ATTR_TEXTDATA in a:
                out.append((font, _xl_str(a[XL_ATTR_TEXTDATA])))
    return out


def external_texts(data, pcfg):
    """แปลง PCL -> ข้อความ ด้วยโปรแกรมภายนอก (GhostPCL txtwrite / render + tesseract)  คืน [(name, text)]"""
    ec = pcfg.get("external_text") or {}
    if not ec.get("enabled"):
        return []
    out = []
    to = float(ec.get("timeout_sec", 40))
    with tempfile.TemporaryDirectory(prefix="pv_") as td:
        src = os.path.join(td, "job.prn")
        with open(src, "wb") as f:
            f.write(data)
        for c in ec.get("commands", []):
            name = c.get("name", "ext")
            try:
                if c.get("out") == "png":
                    pat = os.path.join(td, name + "_%03d.png")
                    subprocess.run([a.replace("{in}", src).replace("{out}", pat) for a in c["cmd"]],
                                   timeout=to, capture_output=True, check=False)
                    pages = sorted(fnmatch.filter(os.listdir(td), name + "_*.png"))
                    txt = []
                    for pg in pages:
                        r = subprocess.run([a.replace("{img}", os.path.join(td, pg)) for a in c["ocr"]],
                                           timeout=to, capture_output=True, check=False)
                        txt.append(r.stdout.decode("utf-8", "ignore"))
                    t = "\n".join(txt)
                else:
                    dst = os.path.join(td, name + ".txt")
                    r = subprocess.run([a.replace("{in}", src).replace("{out}", dst) for a in c["cmd"]],
                                       timeout=to, capture_output=True, check=False)
                    t = open(dst, encoding="utf-8", errors="ignore").read() if os.path.exists(dst) else \
                        r.stdout.decode("utf-8", "ignore")
                if t.strip():
                    out.append((name, t.translate(_THAI_DIGITS)))
            except (OSError, subprocess.SubprocessError, KeyError) as e:
                print(f"[print_verify] external text {name}: {e}")
    return out


@dataclass
class ExtractResult:
    count: object = None
    ok: bool = False
    rule: str = ""
    snippet: str = ""
    reason: str = ""
    candidates: list = field(default_factory=list)


class PrintCountParser:
    """ดึงเลขจำนวนจาก print data ตาม rules ใน config"""

    def __init__(self, pcfg):
        self.pcfg = pcfg
        self.rules = []
        for r in pcfg.get("rules", []):
            if not r.get("enabled", True):
                continue
            try:
                if r.get("type", "regex") == "regex":
                    self.rules.append((r, re.compile(r["pattern"])))
                elif r["type"] == "keyword":
                    kws = [re.escape(k) for k in r.get("keywords", []) if k]
                    if kws:
                        w = int(r.get("window", 40))
                        self.rules.append((r, re.compile(
                            r"(?i)(?:" + "|".join(kws) + r")[^0-9๐-๙]{0,%d}([0-9๐-๙][0-9๐-๙,]{0,6})" % w)))
            except (re.error, KeyError, TypeError, ValueError) as e:
                print(f"[print_verify] skip bad rule {r.get('name')}: {e}")

    def texts(self, data):
        data = bytes(data or b"")
        fmt = detect_format(data)
        if fmt == "PDF":
            return [pdf_bytes_to_text(data).translate(_THAI_DIGITS)]
        out = []
        if self.pcfg.get("pclxl_text", True) and (fmt == "PCL-XL" or b"HP-PCL XL" in data[:65536]):
            runs = pclxl_text_runs(data)
            if runs:
                out.append(" ".join(t for _, t in runs).translate(_THAI_DIGITS))
            if not self.pcfg.get("pclxl_raw_scan", False):     # PCL XL เป็น binary: สแกน byte ดิบมีโอกาสเจอเลขขยะ
                return out
        return out + self._raw_texts(data)

    def _raw_texts(self, data):
        dc = self.pcfg.get("decode", {})
        data = data[: int(dc.get("max_scan_bytes", 20000000))]
        data = re.sub(rb"(?i)(?:\x1b%-12345X)?@PJL[^\n]*\n?|\x1b%-12345X", b" ", data)          # ตัดคำสั่ง PJL (เช่น QTY=1 = จำนวนสำเนา)
        if dc.get("strip_control", True):
            data = _PCL_ESC.sub(b" ", data)
        out, seen = [], set()
        for enc in dc.get("encodings", ["utf-8", "latin-1"]):
            try:
                t = data.decode(enc, errors="ignore")
            except LookupError:
                continue
            if dc.get("strip_control", True):
                t = _CTRL.sub(" ", t)
            if t not in seen:
                seen.add(t)
                out.append(t.translate(_THAI_DIGITS))
        return out

    def extract(self, data):
        try:
            texts = self.texts(data)
        except Exception as e:
            texts, err = [], f"cannot read print data: {e}"
        else:
            err = ""
        r = self._extract_texts(data, texts) if texts and any(t.strip() for t in texts) else \
            ExtractResult(reason=err or f"no text in print data ({detect_format(data or b'')})")
        if r.ok or detect_format(data or b"") == "PDF" or not (self.pcfg.get("external_text") or {}).get("enabled"):
            return r
        if r.reason.startswith(("invalid number", "ambiguous")):
            return r
        for name, t in external_texts(bytes(data), self.pcfg):     # ขั้นที่ 2: GhostPCL / OCR
            r2 = self._extract_texts(data, [t])
            if r2.ok or r2.rule:
                r2.rule = f"{r2.rule}@{name}"
                return r2
        return r

    def _extract_texts(self, data, texts):
        lo, hi = self.pcfg.get("min_count"), self.pcfg.get("max_count")
        policy = self.pcfg.get("match_policy", "consistent")
        nsn = int(self.pcfg.get("snippet_chars", 60))
        for rule, pat in self.rules:
            for t in texts:
                ms = list(pat.finditer(t))
                if not ms:
                    continue
                g = int(rule.get("group", 1)) if rule.get("type", "regex") == "regex" else 1
                cands = []
                for m in ms:
                    try:
                        raw, end = m.group(g), m.end(g)
                    except IndexError:
                        raw, end = m.group(0), m.end()
                    raw = (raw or "").rstrip(",")
                    if re.match(r"[.,]\d", t[end:end + 2]):
                        raw += t[end:end + 2]
                        n, why = None, f"not integer: {raw}"
                    else:
                        n, why = normalize_count(raw, lo, hi)
                    a, b = max(0, m.start() - 20), min(len(t), m.end() + 15)
                    cands.append((n, why, raw, clean_snippet(t[a:b], nsn)))
                valid = [c for c in cands if c[0] is not None]
                name = rule.get("name", "?")
                if not valid:
                    c = cands[0]
                    return ExtractResult(None, False, name, c[3], f"invalid number {c[2]!r}: {c[1]}",
                                         [c[2] for c in cands])
                values = sorted({c[0] for c in valid})
                if policy == "consistent" and len(values) > 1:
                    return ExtractResult(None, False, name, valid[0][3], f"ambiguous: found {values}",
                                         [c[2] for c in cands])
                pick = valid[-1] if policy == "last" else valid[0]
                return ExtractResult(pick[0], True, name, pick[3], "ok", [c[2] for c in cands])
        return ExtractResult(reason=f"no number found by rules ({detect_format(data)})",
                             snippet=clean_snippet(texts[0], nsn))


@dataclass
class GateResult:
    job_id: str = ""
    time: str = ""
    source: str = ""
    size: int = 0
    sha1: str = ""
    fmt: str = ""
    screen_count: object = None
    print_count: object = None
    status: str = HOLD
    allow_print: bool = False
    action: str = ""
    rule: str = ""
    reason: str = ""
    snippet: str = ""


LOG_HEADER = ["datetime", "job_id", "source", "bytes", "sha1", "format", "screen_count", "print_count",
              "status", "allow_print", "action", "rule", "reason", "snippet"]


class PrintGate:
    """
    screen_count_fn : callable -> ค่าบนจอ (อ่าน ณ ตอนที่งานพิมพ์เข้ามา)
    forward_fn      : callable(bytes, meta) ส่งเครื่องพิมพ์ (raise เมื่อไม่สำเร็จ)
                      None = สร้างจาก config,  False = ไม่ส่ง (ผู้เรียกส่งเอง)
    """

    def __init__(self, cfg, screen_count_fn, forward_fn=None, notify=None):
        self.pcfg = load_print_cfg(cfg)
        self.enabled = bool(self.pcfg.get("enabled", True))
        self.parser = PrintCountParser(self.pcfg)
        self.screen_count_fn = screen_count_fn
        self.forward_fn = make_forwarder(self.pcfg) if forward_fn is None else forward_fn
        self.notify = notify or (lambda t, k="info": None)
        self.lock = threading.RLock()
        self.held = {}
        self.last = None
        self.history = []
        self.seq = 0
        self.transport = None
        self._last_screen = None
        self.hold_dir = _abs(self.pcfg.get("hold_dir", "print_spool/hold"))
        self.log_dir = _abs(self.pcfg.get("log_dir", "logs"))

    def screen_count(self):
        try:
            v = self.screen_count_fn() if self.screen_count_fn else None
        except Exception as e:
            return None, f"screen_count error: {e}"
        return normalize_count(v, self.pcfg.get("min_count"), self.pcfg.get("max_count"))

    def decide(self, data, meta=None):
        meta = meta or {}
        data = bytes(data or b"")
        r = GateResult(job_id=meta.get("job_id") or uuid.uuid4().hex[:8],
                       time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), source=str(meta.get("source", "")),
                       size=len(data), sha1=hashlib.sha1(data).hexdigest()[:12], fmt=detect_format(data))
        sc, sc_why = self.screen_count()
        ex = self.parser.extract(data)
        r.screen_count, r.print_count, r.rule, r.snippet = sc, ex.count, ex.rule, ex.snippet
        if not self.enabled:
            r.status, r.allow_print, r.reason = MATCH, True, "verification disabled"
        elif sc is None:
            r.status, r.reason = HOLD, f"screen count invalid ({sc_why})"
        elif not ex.ok:
            if self.pcfg.get("fallback") == "allow":
                r.status, r.allow_print, r.reason = MATCH, True, f"fallback allow: {ex.reason}"
            else:
                r.status, r.reason = HOLD, ex.reason
        elif ex.count == sc:
            r.status, r.allow_print, r.reason = MATCH, True, "print == screen"
        else:
            r.status, r.reason = MISMATCH, f"print {ex.count} != screen {sc}"
        return r

    def submit(self, data, meta=None, forward=True):
        """ตัดสิน + ส่งต่อ/พักงาน  คืน GateResult  (ไม่ raise)"""
        meta = dict(meta or {})
        if self.pcfg.get("capture_raw"):
            self._capture(data, meta)
        try:
            r = self.decide(data, meta)
        except Exception as e:
            r = GateResult(job_id=uuid.uuid4().hex[:8], time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           source=str(meta.get("source", "")), size=len(data or b""), status=HOLD,
                           reason=f"internal error: {e}")
        if r.allow_print and forward and self.forward_fn:
            try:
                r.action = self.forward_fn(bytes(data), dict(meta, job_id=r.job_id)) or "FORWARDED"
            except Exception as e:
                r.status, r.allow_print, r.action, r.reason = HOLD, False, FORWARD_ERROR, f"forward failed: {e}"
        elif r.allow_print:
            r.action = "ALLOW (caller forwards)"
        if not r.allow_print:
            r.action = r.action or "HELD"
            self._hold(data, meta, r)
        self._record(r)
        self.notify(f"Print {r.status}: screen {r.screen_count} / print {r.print_count}",
                    "ok" if r.allow_print else ("error" if r.status == MISMATCH else "info"))
        return r

    def _capture(self, data, meta):
        try:
            d = _abs(self.pcfg.get("capture_dir", "captures"))
            os.makedirs(d, exist_ok=True)
            ext = {"PDF": ".pdf", "PCL-XL": ".pxl", "PCL5": ".pcl", "PostScript": ".ps"}.get(detect_format(data), ".prn")
            with open(os.path.join(d, f"{datetime.now():%Y%m%d_%H%M%S_%f}{ext}"), "wb") as f:
                f.write(bytes(data or b""))
        except OSError as e:
            print(f"[print_verify] capture error: {e}")

    def _hold(self, data, meta, r):
        with self.lock:
            self.held[r.job_id] = (bytes(data or b""), meta, r)
        try:
            os.makedirs(self.hold_dir, exist_ok=True)
            ext = ".pdf" if r.fmt == "PDF" else ".bin"
            with open(os.path.join(self.hold_dir, r.job_id + ext), "wb") as f:
                f.write(bytes(data or b""))
            with open(os.path.join(self.hold_dir, r.job_id + ".json"), "w", encoding="utf-8") as f:
                json.dump(asdict(r), f, ensure_ascii=False, indent=1)
        except OSError as e:
            print(f"[print_verify] cannot save held job: {e}")

    def _unhold_files(self, job_id):
        for ext in (".bin", ".pdf", ".json"):
            try:
                os.remove(os.path.join(self.hold_dir, job_id + ext))
            except OSError:
                pass

    def held_jobs(self):
        with self.lock:
            return [r for _, _, r in self.held.values()]

    def recheck(self, job_id=None):
        out = []
        with self.lock:
            ids = [job_id] if job_id else list(self.held)
        for jid in ids:
            with self.lock:
                item = self.held.get(jid)
            if not item:
                continue
            data, meta, _ = item
            r = self.decide(data, dict(meta, job_id=jid))
            r.action = "RECHECK"
            if r.allow_print:
                r = self._forward_held(jid, data, meta, r, "RECHECK_RELEASED")
            else:
                with self.lock:
                    self.held[jid] = (data, meta, r)
                self._record(r)
            out.append(r)
        return out

    def release(self, job_id=None, operator=""):
        if not self.pcfg.get("allow_operator_release", True):
            return None
        with self.lock:
            if job_id is None and self.held:
                job_id = list(self.held)[-1]
            item = self.held.get(job_id)
        if not item:
            return None
        data, meta, old = item
        r = GateResult(**{**asdict(old), "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        r.status, r.allow_print = RELEASED, True
        r.reason = f"operator override{(' by ' + operator) if operator else ''} ({old.status}: {old.reason})"
        return self._forward_held(job_id, data, meta, r, "OPERATOR_RELEASE")

    def discard(self, job_id=None, operator=""):
        with self.lock:
            if job_id is None and self.held:
                job_id = list(self.held)[-1]
            item = self.held.pop(job_id, None)
        if not item:
            return None
        r = GateResult(**{**asdict(item[2]), "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        r.status, r.allow_print, r.action = DISCARDED, False, "DISCARD"
        r.reason = f"discarded{(' by ' + operator) if operator else ''}"
        self._unhold_files(job_id)
        self._record(r)
        return r

    def _forward_held(self, job_id, data, meta, r, action):
        if not self.forward_fn:
            # ไม่มีตัวส่งเครื่องพิมพ์ -> ห้ามรายงานว่าปล่อยสำเร็จ  งานยังถูกพักไว้
            r.status, r.allow_print, r.action = HOLD, False, "NO_FORWARDER"
            r.reason = "no printer forwarder configured - job kept on hold"
            with self.lock:
                self.held[job_id] = (data, meta, r)
            self._record(r)
            return r
        try:
            res = self.forward_fn(data, dict(meta, job_id=job_id))
            r.action = action + (f" ({res})" if res and res != "FORWARDED" else "")
            with self.lock:
                self.held.pop(job_id, None)
            self._unhold_files(job_id)
        except Exception as e:
            r.status, r.allow_print, r.action, r.reason = HOLD, False, FORWARD_ERROR, f"forward failed: {e}"
            with self.lock:
                self.held[job_id] = (data, meta, r)
        self._record(r)
        return r

    def on_screen_change(self):
        if not self.pcfg.get("auto_release_on_match") or not self.held:
            return
        sc, _ = self.screen_count()
        if sc != self._last_screen:
            self._last_screen = sc
            self.recheck()

    def record_action(self, r, action, reason=None):
        """ให้ตัวพิมพ์ภายนอก (Qt) บันทึกผลการพิมพ์จริง"""
        r = GateResult(**{**asdict(r), "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "action": action})
        if reason:
            r.reason = reason
        self._record(r)

    def _record(self, r):
        with self.lock:
            self.seq += 1
            self.last = r
            self.history.append(r)
            del self.history[:-300]
        print(f"[PRINT] {r.time} job={r.job_id} {r.fmt} screen={r.screen_count} print={r.print_count} "
              f"{r.status} allow={r.allow_print} {r.action} rule={r.rule} | {r.reason} | {r.snippet!r}",
              flush=True)
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            p = os.path.join(self.log_dir, f"print_verify_{datetime.now():%Y%m%d}.csv")
            new = not os.path.exists(p)
            with open(p, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(LOG_HEADER)
                w.writerow([r.time, r.job_id, r.source, r.size, r.sha1, r.fmt,
                            "" if r.screen_count is None else r.screen_count,
                            "" if r.print_count is None else r.print_count,
                            r.status, r.allow_print, r.action, r.rule, r.reason, r.snippet])
        except OSError as e:
            print(f"[print_verify] log error: {e}")

    def snapshot(self):
        sc, why = self.screen_count()
        with self.lock:
            return dict(enabled=self.enabled, screen_count=sc, screen_reason=why, last=self.last,
                        held=len(self.held), seq=self.seq, transport=self.pcfg.get("transport"),
                        test_mode=bool(self.pcfg.get("test_mode")),
                        running=bool(self.transport and self.transport.alive()),
                        error=getattr(self.transport, "error", "") if self.transport else "")

    def start(self):
        if not self.enabled:
            return None
        cls = {"pdf_watch": PdfWatchTransport, "network": NetworkTransport, "folder": FolderTransport,
               "gadget": GadgetTransport}.get(self.pcfg.get("transport", "none"))
        if not cls:
            return None
        self.transport = cls(self)
        self.transport.start()
        return self.transport

    def stop(self):
        if self.transport:
            self.transport.stop()


# ================================================================ forwarders
class OutFolderWriter:
    """test_mode / folder: เขียนงานที่ผ่านลงโฟลเดอร์"""

    def __init__(self, folder):
        self.folder = folder

    def __call__(self, data, meta=None):
        os.makedirs(self.folder, exist_ok=True)
        ext = ".pdf" if detect_format(data) == "PDF" else ".prn"
        src = os.path.splitext(os.path.basename((meta or {}).get("source") or "job"))[0][:60]
        src = re.sub(r"[^\w\-]", "_", src)
        name = f"{datetime.now():%Y%m%d_%H%M%S_%f}_{src}{ext}"
        tmp = os.path.join(self.folder, name + ".part")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(self.folder, name))
        return "TEST_SAVED"


class TcpRawPrinter:
    def __init__(self, host, port=9100, timeout=8.0):
        self.host, self.port, self.timeout = host, int(port), timeout

    def __call__(self, data, meta=None):
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            s.settimeout(max(self.timeout, 30))
            s.sendall(data)
            try:
                s.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        return "FORWARDED"


class DeviceWriter:
    def __init__(self, path):
        self.path = path

    def __call__(self, data, meta=None):
        with open(self.path, "wb", buffering=0) as f:
            f.write(data)
        return "FORWARDED"


class QueuedPdfPrinter:
    """PDF ต้องพิมพ์ใน Qt main thread  -> ใส่คิว แล้วให้ UI ดึงไปพิมพ์ (packing_counter/print_panel.py)"""

    def __init__(self):
        self.q = queue.Queue()

    def __call__(self, data, meta=None):
        self.q.put((data, dict(meta or {})))
        return "QUEUED_TO_PRINTER"


def output_forwarder(target, timeout=8.0):
    """'tcp://host:port' | 'host:port' -> RAW 9100,   '/dev/usb/lp0' -> USB printer"""
    t = str(target or "").strip()
    if t.startswith("tcp://") or (":" in t and not t.startswith("/") and not re.match(r"^[A-Za-z]:\\", t)):
        hp = t[6:] if t.startswith("tcp://") else t
        host, _, port = hp.rpartition(":")
        return TcpRawPrinter(host or hp, int(port or 9100), timeout)
    return DeviceWriter(t)


def make_forwarder(pcfg):
    if pcfg.get("test_mode"):
        return OutFolderWriter(_abs(pcfg.get("out_dir", "print_spool/out")))
    t = pcfg.get("transport")
    if t == "pdf_watch":
        return QueuedPdfPrinter()
    if t == "network":
        n = pcfg["network"]
        return TcpRawPrinter(n["printer_host"], int(n["printer_port"]), float(n.get("connect_timeout_sec", 8)))
    if t == "gadget":
        return output_forwarder(pcfg["gadget"]["output"], float(pcfg["network"].get("connect_timeout_sec", 8)))
    if t == "folder":
        return OutFolderWriter(_abs(pcfg["folder"]["outbox"]))
    if t == "remote":
        return False
    return False


# ================================================================ transports
def recv_job(conn, idle_sec=10.0, max_bytes=200000000):
    conn.settimeout(idle_sec)
    buf = bytearray()
    while len(buf) < max_bytes:
        try:
            chunk = conn.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        buf += chunk
    return bytes(buf)


class _Transport:
    def __init__(self, gate):
        self.gate, self.cfg = gate, gate.pcfg
        self._stop = threading.Event()
        self.th = None
        self.error = ""

    def start(self):
        self.th = threading.Thread(target=self._safe_run, daemon=True)
        self.th.start()

    def stop(self):
        self._stop.set()

    def alive(self):
        return bool(self.th and self.th.is_alive())

    def _safe_run(self):
        while not self._stop.is_set():
            try:
                self.run()
            except Exception as e:
                self.error = str(e)
                print(f"[print_verify] transport error: {e}", flush=True)
                self._stop.wait(2.0)


class _FileWatch(_Transport):
    folder, patterns, poll, settle, only_new, remove = "", [], 0.5, 0.6, False, False

    def run(self):
        os.makedirs(self.folder, exist_ok=True)
        t0 = time.time()
        seen = {}
        self.error = ""
        while not self._stop.is_set():
            now = time.time()
            for name in sorted(os.listdir(self.folder)):
                p = os.path.join(self.folder, name)
                if name.endswith((".part", ".crdownload", ".tmp")) or not os.path.isfile(p):
                    continue
                if not any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in self.patterns):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if self.only_new and st.st_mtime < t0 - 2:
                    continue
                key = (st.st_size, st.st_mtime)
                prev = seen.get(p)
                if prev is None or prev[0] != key:
                    seen[p] = (key, now, False)
                    continue
                if prev[2] or now - prev[1] < self.settle:
                    continue
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                    if self.remove:
                        os.remove(p)
                except OSError:
                    continue
                seen[p] = (key, now, True)
                self.gate.submit(data, {"source": name, "path": p})
            self._stop.wait(self.poll)


class PdfWatchTransport(_FileWatch):
    def __init__(self, gate):
        super().__init__(gate)
        c = self.cfg["pdf_watch"]
        self.folder, self.patterns = _abs(c["dir"]), c["patterns"]
        self.poll, self.settle, self.only_new = float(c["poll_sec"]), float(c["settle_sec"]), bool(c["only_new"])


class FolderTransport(_FileWatch):
    def __init__(self, gate):
        super().__init__(gate)
        c = self.cfg["folder"]
        self.folder, self.patterns = _abs(c["inbox"]), c["patterns"]
        self.poll, self.settle, self.remove = float(c["poll_sec"]), float(c["settle_sec"]), True


class NetworkTransport(_Transport):
    def run(self):
        n = self.cfg["network"]
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind((n.get("listen_host", "0.0.0.0"), int(n.get("listen_port", 9100))))
        except OSError as e:
            srv.close()
            raise OSError(f"cannot listen on port {n.get('listen_port')}: {e}")
        srv.listen(8)
        srv.settimeout(0.5)
        self.error = ""
        allowed = set(n.get("allowed_clients") or [])
        try:
            while not self._stop.is_set():
                try:
                    conn, addr = srv.accept()
                except socket.timeout:
                    continue
                if allowed and addr[0] not in allowed:
                    conn.close()
                    continue
                threading.Thread(target=self._handle, args=(conn, addr), daemon=True).start()
        finally:
            srv.close()

    def _handle(self, conn, addr):
        n = self.cfg["network"]
        try:
            with conn:
                data = recv_job(conn, float(n.get("recv_idle_sec", 10)), int(n.get("max_job_bytes", 200000000)))
            if data:
                self.gate.submit(data, {"source": f"lan:{addr[0]}"})
        except Exception as e:
            print(f"[print_verify] client {addr} error: {e}")


_UEL = b"\x1b%-12345X"
_PJL_EOJ = re.compile(rb"@PJL\s+EOJ[^\n]*\n?", re.I)
GADGET_GET_PRINTER_STATUS = 0x80016721       # _IOR('g', 0x21, unsigned char)
GADGET_SET_PRINTER_STATUS = 0xC0016722       # _IOWR('g', 0x22, unsigned char)
PRINTER_NOT_ERROR, PRINTER_SELECTED, PRINTER_PAPER_EMPTY = 0x08, 0x10, 0x20


class JobSplitter:
    """ต่อ byte stream จาก USB เป็นงานพิมพ์ทีละงาน
    จบงานเมื่อ (1) เจอ @PJL EOJ แล้วตามด้วย UEL   หรือ  (2) เงียบเกิน job_idle_sec   หรือ (3) เกิน max_job_bytes"""

    def __init__(self, idle_sec=3.0, end_on_eoj=True, max_bytes=200000000):
        self.idle, self.end_on_eoj, self.max = float(idle_sec), bool(end_on_eoj), int(max_bytes)
        self.buf, self.last_t, self._scan = bytearray(), 0.0, 0

    def feed(self, chunk, now=None):
        """คืน list ของงานที่ครบแล้ว"""
        now = time.time() if now is None else now
        jobs = []
        if chunk:
            self.buf += chunk
            self.last_t = now
            while self.end_on_eoj:
                m = _PJL_EOJ.search(self.buf, max(0, self._scan - 64))
                if not m:
                    self._scan = len(self.buf)
                    break
                k = self.buf.find(_UEL, m.end())
                if k < 0:
                    self._scan = m.start()
                    break
                end = k + len(_UEL)
                jobs.append(bytes(self.buf[:end]))
                del self.buf[:end]
                self._scan = 0
            if len(self.buf) >= self.max:
                jobs.append(bytes(self.buf))
                self.buf, self._scan = bytearray(), 0
        return jobs

    def tick(self, now=None):
        now = time.time() if now is None else now
        if self.buf and now - self.last_t >= self.idle:
            data = bytes(self.buf)
            self.buf, self._scan = bytearray(), 0
            if data.strip(b"\x00\x1b%-12345X\r\n "):     # ข้าม UEL ว่าง ๆ
                return [data]
        return []


class GadgetTransport(_Transport):
    """Raspberry Pi USB OTG printer gadget: คอม -> /dev/g_printer0 -> ตรวจ -> เครื่องพิมพ์"""

    def set_status(self, fd, status=PRINTER_SELECTED | PRINTER_NOT_ERROR):
        try:
            import fcntl
            fcntl.ioctl(fd, GADGET_SET_PRINTER_STATUS, bytearray([status]))
        except Exception as e:                                  # ไม่ใช่ g_printer จริง (เช่น FIFO ทดสอบ)
            print(f"[print_verify] printer status ioctl skipped: {e}")

    def run(self):
        import select
        gc = self.cfg["gadget"]
        sp = JobSplitter(gc.get("job_idle_sec", 3.0), gc.get("end_on_pjl_eoj", True), gc.get("max_job_bytes", 200000000))
        path = gc["input"]
        if not os.path.exists(path):
            raise OSError(f"{path} not found (USB gadget not configured / cable not connected)")
        fd = os.open(path, os.O_RDWR | getattr(os, "O_NONBLOCK", 0)) if not _is_fifo(path) else \
            os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        self.error = ""
        if gc.get("set_printer_status", True) and not _is_fifo(path):
            self.set_status(fd)
        try:
            while not self._stop.is_set():
                r, _, _ = select.select([fd], [], [], 0.25)
                chunk = b""
                if r:
                    try:
                        chunk = os.read(fd, 65536)
                    except BlockingIOError:
                        chunk = b""
                    if not chunk and _is_fifo(path):
                        time.sleep(0.05)
                for job in sp.feed(chunk) + sp.tick():
                    self.gate.submit(job, {"source": f"usb:{os.path.basename(path)}"})
            for job in sp.tick(time.time() + 1e9):
                self.gate.submit(job, {"source": f"usb:{os.path.basename(path)}"})
        finally:
            os.close(fd)


def _is_fifo(path):
    import stat
    try:
        return stat.S_ISFIFO(os.stat(path).st_mode)
    except OSError:
        return False


# ================================================================ HTTP (Pi <-> โปรแกรมนับ)
def _http_json(url, token="", data=None, timeout=2.0):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": token or ""},
                                 method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class HttpScreenCount:
    """(Pi) อ่าน screen_count จากโปรแกรมนับบน PC  -  ต่อไม่ได้ = raise -> gate ตัดสิน HOLD"""

    def __init__(self, url, token="", timeout=2.0):
        self.url, self.token, self.timeout = url, token, float(timeout)
        self.last_info = {}

    def __call__(self):
        d = _http_json(self.url, self.token, timeout=self.timeout)
        self.last_info = d
        return d.get("screen_count")


class _JsonHandler(BaseHTTPRequestHandler):
    server_version = "PrintGate/4"

    def log_message(self, *a):
        pass

    def _send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "html" in ctype or "json" in ctype else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        cfg = self.server.cfg
        allowed = set(cfg.get("allowed_clients") or [])
        if allowed and self.client_address[0] not in allowed and self.client_address[0] != "127.0.0.1":
            return False
        return not cfg.get("token") or self.headers.get("X-Token", "") == cfg.get("token")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n).decode() or "{}") if n else {}
        except ValueError:
            return {}


class CountServer:
    """(PC โปรแกรมนับ)  GET /count  -> {"screen_count", "batch", "total", "last_batch", ...}"""

    def __init__(self, info_fn, cfg):
        self.info_fn, self.cfg, self.httpd = info_fn, dict(cfg or {}), None

    def start(self):
        outer = self

        class H(_JsonHandler):
            def do_GET(self):
                if not self._auth():
                    return self._send(403, {"error": "forbidden"})
                if self.path.split("?")[0] in ("/count", "/"):
                    try:
                        return self._send(200, dict(outer.info_fn(), time=datetime.now().isoformat(timespec="seconds")))
                    except Exception as e:
                        return self._send(500, {"error": str(e)})
                self._send(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer((self.cfg.get("host", "0.0.0.0"), int(self.cfg.get("port", 8765))), H)
        self.httpd.cfg = self.cfg
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


_DASH = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pi Print Gate</title><style>
body{font-family:Segoe UI,Arial,sans-serif;background:#f3f5f9;margin:0;padding:16px;color:#0f172a}
.c{background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:16px;margin-bottom:12px}
.g{display:flex;gap:12px}.g>div{flex:1;text-align:center}.l{color:#64748b;font-size:12px;font-weight:700}
.v{font-size:48px;font-weight:900}.s{display:inline-block;padding:4px 14px;border-radius:12px;font-weight:800}
.MATCH,.PRINTED{background:#dcfce7;color:#16a34a}.MISMATCH,.FORWARD_ERROR{background:#fee2e2;color:#dc2626}
.HOLD,.RELEASED{background:#fef3c7;color:#d97706}button{padding:10px 16px;border-radius:10px;border:1px solid #cbd5e1;
background:#fff;font-weight:700;margin-right:6px}table{width:100%;border-collapse:collapse;font-size:12px}
td,th{border-bottom:1px solid #eef2f6;padding:4px;text-align:left}</style></head><body>
<div class="c"><b>PI PRINT GATE</b> <span id="mode" class="s"></span> <span id="st" class="s"></span>
 <span id="held" class="s"></span><div id="err" style="color:#dc2626"></div></div>
<div class="c g"><div><div class="l">SCREEN COUNT</div><div class="v" id="sc">-</div></div>
<div><div class="l">PRINT COUNT</div><div class="v" id="pc">-</div></div></div>
<div class="c"><div id="why" style="font-size:13px"></div><br>
<button onclick="act('recheck')">Re-check</button><button onclick="act('release')">Release</button>
<button onclick="act('discard')">Discard</button></div>
<div class="c"><table><thead><tr><th>time</th><th>screen</th><th>print</th><th>status</th><th>action</th><th>reason</th></tr></thead>
<tbody id="hist"></tbody></table></div>
<script>
let tok=localStorage.getItem('pgtok')||'';
function h(x){return String(x??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
async function act(a){if(a==='release'&&!confirm('Release WITHOUT matching?'))return;
 let r=await fetch('/api/'+a,{method:'POST',headers:{'X-Token':tok,'Content-Type':'application/json'},body:JSON.stringify({operator:'web'})});
 if(r.status===403){tok=prompt('Token')||'';localStorage.setItem('pgtok',tok);} load();}
async function load(){try{let d=await (await fetch('/api/status',{headers:{'X-Token':tok}})).json();
 let L=d.last||{};document.getElementById('sc').textContent=d.screen_count??'-';
 document.getElementById('pc').textContent=L.print_count??'-';
 let st=document.getElementById('st');st.textContent=L.status||'WAITING';st.className='s '+(L.status||'');
 let m=document.getElementById('mode');m.textContent=d.test_mode?'TEST':'LIVE';m.className='s '+(d.test_mode?'HOLD':'MATCH');
 let hd=document.getElementById('held');hd.textContent='HELD '+d.held;hd.className='s '+(d.held?'MISMATCH':'');
 document.getElementById('why').textContent=(L.time||'')+'  '+(L.action||'')+'  '+(L.reason||'')+(L.snippet?'  "'+L.snippet+'"':'');
 document.getElementById('err').textContent=d.error||'';
 document.getElementById('hist').innerHTML=(d.history||[]).slice().reverse().map(r=>'<tr><td>'+h(r.time)+'</td><td>'+h(r.screen_count)+
 '</td><td>'+h(r.print_count)+'</td><td><span class="s '+h(r.status)+'">'+h(r.status)+'</span></td><td>'+h(r.action)+'</td><td>'+h(r.reason)+'</td></tr>').join('');
}catch(e){document.getElementById('err').textContent='connection: '+e}}
load();setInterval(load,1000);
</script></body></html>"""


def _result_dict(r):
    return asdict(r) if r is not None else None


class GateApiServer:
    """(Pi) GET /  dashboard,  GET /api/status,  POST /api/recheck|release|discard  {job_id, operator}"""

    def __init__(self, gate):
        self.gate, self.cfg, self.httpd = gate, dict(gate.pcfg.get("api") or {}), None

    def start(self):
        gate = self.gate

        class H(_JsonHandler):
            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/", "/index.html"):
                    return self._send(200, _DASH.encode("utf-8"), "text/html")
                if not self._auth():
                    return self._send(403, {"error": "forbidden"})
                if path == "/api/status":
                    s = gate.snapshot()
                    s["last"] = _result_dict(s["last"])
                    s["held_jobs"] = [_result_dict(r) for r in gate.held_jobs()]
                    with gate.lock:
                        s["history"] = [_result_dict(r) for r in gate.history[-30:]]
                    return self._send(200, s)
                self._send(404, {"error": "not found"})

            def do_POST(self):
                if not self._auth():
                    return self._send(403, {"error": "forbidden"})
                b = self._body()
                a = self.path.split("?")[0].rsplit("/", 1)[-1]
                jid, op = b.get("job_id") or None, str(b.get("operator") or "")[:40]
                if a == "recheck":
                    res = [_result_dict(r) for r in gate.recheck(jid)]
                elif a == "release":
                    res = _result_dict(gate.release(jid, operator=op))
                elif a == "discard":
                    res = _result_dict(gate.discard(jid, operator=op))
                else:
                    return self._send(404, {"error": "unknown action"})
                self._send(200, {"ok": True, "result": res})

        self.httpd = ThreadingHTTPServer((self.cfg.get("host", "0.0.0.0"), int(self.cfg.get("port", 8080))), H)
        self.httpd.cfg = self.cfg
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


class RemoteGate:
    """(PC) interface เดียวกับ PrintGate สำหรับการ์ด PRINT CHECK  แต่ข้อมูล/การตัดสินอยู่บน Pi
    ดึงสถานะใน thread แยก (UI ไม่ค้างถ้า Pi ไม่ตอบ)"""

    def __init__(self, cfg, screen_count_fn, notify=None):
        self.pcfg = load_print_cfg(cfg)
        rc = self.pcfg.get("remote_gate") or {}
        self.url, self.token = rc.get("url", "").rstrip("/"), rc.get("token", "")
        self.poll = float(rc.get("poll_sec", 1.0))
        self.enabled = bool(self.pcfg.get("enabled", True))
        self.screen_count_fn = screen_count_fn
        self.notify = notify or (lambda t, k="info": None)
        self.forward_fn = None
        self.lock = threading.RLock()
        self.last, self.history, self._held, self._remote = None, [], [], {}
        self.error, self._stop = "connecting...", threading.Event()
        self._seen_seq = None

    @staticmethod
    def _gr(d):
        if not d:
            return None
        keys = GateResult.__dataclass_fields__
        return GateResult(**{k: v for k, v in d.items() if k in keys})

    def _loop(self):
        while not self._stop.is_set():
            try:
                d = _http_json(self.url + "/api/status", self.token, timeout=2.0)
                with self.lock:
                    self._remote = d
                    self.last = self._gr(d.get("last"))
                    self._held = [self._gr(x) for x in d.get("held_jobs") or []]
                    self.history = [self._gr(x) for x in d.get("history") or []]
                    self.error = d.get("error") or ""
                    seq = d.get("seq")
                if self._seen_seq is not None and seq != self._seen_seq and self.last:
                    L = self.last
                    self.notify(f"Print {L.status}: screen {L.screen_count} / print {L.print_count}",
                                "ok" if L.allow_print else ("error" if L.status == MISMATCH else "info"))
                self._seen_seq = seq
            except Exception as e:
                with self.lock:
                    self.error = f"Pi gate offline: {e}"
            self._stop.wait(self.poll)

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def stop(self):
        self._stop.set()

    def _post(self, action, **body):
        def job():
            try:
                _http_json(f"{self.url}/api/{action}", self.token, body, timeout=5.0)
            except Exception as e:
                self.notify(f"Pi {action} failed: {e}", "error")
        threading.Thread(target=job, daemon=True).start()
        return True

    def held_jobs(self):
        with self.lock:
            return list(self._held)

    def recheck(self, job_id=None):
        return self._post("recheck", job_id=job_id) if self._held else []

    def release(self, job_id=None, operator=""):
        return self._post("release", job_id=job_id, operator=operator)

    def discard(self, job_id=None, operator=""):
        return self._post("discard", job_id=job_id, operator=operator)

    def on_screen_change(self):
        pass

    def record_action(self, r, action, reason=None):
        pass

    def snapshot(self):
        try:
            sc, why = normalize_count(self.screen_count_fn(), self.pcfg.get("min_count"), self.pcfg.get("max_count"))
        except Exception as e:
            sc, why = None, str(e)
        with self.lock:
            d = self._remote
            return dict(enabled=self.enabled, screen_count=sc, screen_reason=why, last=self.last,
                        held=len(self._held), seq=d.get("seq"), transport="remote (Pi " + self.url + ")",
                        test_mode=bool(d.get("test_mode", True)), running=not self.error, error=self.error)


def _cli():
    ap = argparse.ArgumentParser(description="Test print count extraction / gate decision")
    ap.add_argument("--config", default=os.path.join(BASE, "config.json"))
    ap.add_argument("--text")
    ap.add_argument("--file")
    ap.add_argument("--screen")
    a = ap.parse_args()
    cfg = {}
    if os.path.exists(a.config):
        with open(a.config, encoding="utf-8") as f:
            cfg = json.load(f)
    pcfg = load_print_cfg(cfg)
    data = a.text.encode("utf-8") if a.text is not None else open(a.file, "rb").read()
    print(f"format : {detect_format(data)}   {len(data)} bytes")
    runs = pclxl_text_runs(data)
    if runs:
        print(f"PCL XL text runs ({len(runs)}):")
        for fnt, t in runs[:80]:
            print(f"   [{fnt}] {t!r}")
    ex = PrintCountParser(pcfg).extract(data)
    print(f"extract: count={ex.count} ok={ex.ok} rule={ex.rule!r} reason={ex.reason!r}")
    print(f"         snippet={ex.snippet!r} candidates={ex.candidates}")
    if a.screen is not None:
        g = PrintGate(dict(pcfg, transport="none"), lambda: a.screen, forward_fn=False)
        r = g.decide(data, {"source": "cli"})
        print(f"decision: screen={r.screen_count} print={r.print_count} -> {r.status} "
              f"allow_print={r.allow_print}  ({r.reason})")


if __name__ == "__main__":
    _cli()
