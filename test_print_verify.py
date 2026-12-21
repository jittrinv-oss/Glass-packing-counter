# -*- coding: utf-8 -*-
"""Self-test: python tools/test_print_verify.py   (ต้องมี pypdf หรือ pypdfium2 สำหรับกรณี PDF)"""
import os, sys, time, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import print_count_verify as pcv

TMP = os.path.join(HERE, "_pv_test")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP)


def make_pdf(path, qty, extra=None):
    """PDF ฉลากจำลอง (ใช้ PyMuPDF ถ้ามี ไม่งั้นเขียน PDF ง่าย ๆ เอง)"""
    items = [(40, 60, "LINE"), (40, 90, "HD"), (60, 500, "EODC075"), (330, 500, "E312"), (400, 500, "0116"),
             (460, 520, "3.10 mm."), (540, 515, str(qty)), (545, 540, "PCS"), (60, 600, "04/10/2019"),
             (330, 580, "ATS-02"), (420, 580, "10")] + ([(60, 700, extra)] if extra else [])
    try:
        import fitz
        d = fitz.open()
        p = d.new_page()
        for x, y, t in items:
            p.insert_text((x, y), t, fontsize=12)
        d.save(path, deflate=True)
        return
    except ImportError:
        pass
    content = "BT /F1 12 Tf " + " ".join(f"1 0 0 1 {x} {842 - y} Tm ({t}) Tj" for x, y, t in items) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF".encode()
    open(path, "wb").write(out)


P = pcv.PrintCountParser(pcv.load_print_cfg({}))
for q, extra in ((30, None), (25, None), (30, "40 PCS")):
    make_pdf(os.path.join(TMP, f"label_{q}_{bool(extra)}.pdf"), q, extra)
rd = lambda n: open(os.path.join(TMP, n), "rb").read()
cases = [
    ("PDF label 30", rd("label_30_False.pdf"), 30),
    ("PDF label 25", rd("label_25_False.pdf"), 25),
    ("PDF ambiguous", rd("label_30_True.pdf"), None),
    ("broken PDF", b"%PDF-1.4 garbage", None),
    ("text QTY", b"Model BTP-7A\r\nQTY: 5\r\n", 5),
    ("thai", "จำนวน : ๕ แผ่น".encode(), 5),
    ("cp874", "จำนวน 12 แผ่น".encode("cp874"), 12),
    ("ZPL", b"^XA^FO50,100^FDQTY 3^FS^XZ", 3),
    ("PCL", b"\x1bE\x1b&l25X\x1b(s0p12h0s3b4099T Quantity = 25 pcs\x0c\x1bE", 25),
    ("PS", b"%!PS-Adobe-3.0\n72 700 moveto (QTY: 4) show\nshowpage", 4),
    ("no number", b"Model BTP-7A Lot 2612A", None),
    ("decimal", b"QTY: 5.5", None),
    ("zero", b"QTY: 0", None),
    ("binary", bytes(range(256)) * 20, None),
    ("empty", b"", None),
]
ok = True
for name, data, exp in cases:
    r = P.extract(data)
    good = r.count == exp
    ok &= good
    print(f"{'OK ' if good else 'BAD'} {name:14s} count={r.count!s:5s} rule={r.rule:13s} {r.reason} | {r.snippet!r}")

# gate logic
screen = {"v": 30}
sent = []
cfg = {"print_verify": {"transport": "none", "log_dir": TMP + "/logs", "hold_dir": TMP + "/hold", "test_mode": False}}
g = pcv.PrintGate(cfg, lambda: screen["v"], forward_fn=lambda d, m: sent.append(d) or "FORWARDED")
assert g.submit(rd("label_30_False.pdf")).status == "MATCH" and len(sent) == 1
r2 = g.submit(rd("label_25_False.pdf"))
assert r2.status == "MISMATCH" and not r2.allow_print and len(sent) == 1
assert g.submit(b"no number").status == "HOLD"
screen["v"] = None
assert "screen" in g.submit(b"QTY: 5").reason
screen["v"] = 25
assert g.recheck(r2.job_id)[0].status == "MATCH" and len(sent) == 2
assert g.release(operator="op").status == "RELEASED" and len(sent) == 3
assert g.discard().status == "DISCARDED"
bad = pcv.PrintGate(cfg, lambda: 5, forward_fn=lambda d, m: (_ for _ in ()).throw(OSError("printer offline")))
r = bad.submit(b"QTY: 5")
assert r.status == "HOLD" and r.action == "FORWARD_ERROR"
nf = pcv.PrintGate(cfg, lambda: 5, forward_fn=False)
rnf = nf.submit(b"QTY: 9")
assert rnf.status == "MISMATCH"
rr = nf.release()
assert rr.status == "HOLD" and rr.action == "NO_FORWARDER" and len(nf.held_jobs()) == 1
print("gate logic OK")

# PCL XL / PCL5 / external text (GhostPCL/OCR stand-in)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "pi_otg_gate", "tools"))
import make_test_pcl as mk
P = pcv.PrintCountParser(pcv.load_print_cfg({}))
assert P.extract(mk.pclxl(mk.label(30))).count == 30
assert P.extract(mk.pclxl(mk.label(25), wide=True)).count == 25
assert P.extract(mk.pcl5(mk.label(12))).count == 12
remap = {c: i + 3 for i, c in enumerate(sorted(set("LINEHDODC07531.0mPCS/29AT-")))}
assert P.extract(mk.pclxl(mk.label(30), remap=remap)).count is None          # font remapped -> HOLD
assert P.extract(mk.pclxl([(1, 1, "HELLO")], copies=3)).count is None       # PJL QTY=3 is not label qty
ext = pcv.load_print_cfg({"external_text": {"enabled": True, "commands": [
    {"name": "fake_ocr", "out": "txt", "cmd": [sys.executable, "-c",
     "import sys;open(sys.argv[1],'w').write('LOT 77  30 PCS')", "{out}"]}]}})
r = pcv.PrintCountParser(ext).extract(mk.pclxl(mk.label(30), remap=remap))
assert r.count == 30 and r.rule == "number_PCS@fake_ocr", r
sp = pcv.JobSplitter(idle_sec=1.0)
two = mk.pcl5(mk.label(1)) + mk.pclxl(mk.label(2))
jobs = sum((sp.feed(two[i:i + 50], now=0) for i in range(0, len(two), 50)), [])
assert len(jobs) == 2 and jobs[0] + jobs[1] == two
assert sp.feed(b"\x1bEQTY: 4", now=10) == [] and sp.tick(now=10.5) == [] and len(sp.tick(now=11.1)) == 1
print("PCL / external / splitter OK")

# pdf_watch + test_mode (writes print_spool/out)
wd, od = TMP + "/Downloads", TMP + "/out"
os.makedirs(wd)
gw = pcv.PrintGate({"print_verify": {"transport": "pdf_watch", "test_mode": True, "out_dir": od,
                                     "pdf_watch": {"dir": wd, "poll_sec": 0.2, "settle_sec": 0.3},
                                     "log_dir": TMP + "/logs", "hold_dir": TMP + "/hold"}}, lambda: 30)
gw.start()
time.sleep(0.5)
shutil.copy(os.path.join(TMP, "label_30_False.pdf"), wd + "/ManualTPS_Kanban_ControlCard_report_A.pdf")
shutil.copy(os.path.join(TMP, "label_25_False.pdf"), wd + "/ManualTPS_Kanban_ControlCard_report_B.pdf")
time.sleep(2.0)
gw.stop()
outs = os.listdir(od) if os.path.isdir(od) else []
held = [(h.print_count, h.status) for h in gw.held_jobs()]
print("pdf_watch out:", outs, "held:", held)
assert len(outs) == 1 and held == [(25, "MISMATCH")]
print("ALL", "PASS" if ok else "FAIL")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if ok else 1)
