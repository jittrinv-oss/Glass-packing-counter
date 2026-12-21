"""Command line entry point and application startup."""

import argparse
import sys
import time
from core import (
    load_cfg,
    parse_days,
    make_daily_report,
    train_zone,
    ZONE_ORDER,
)

from . import APP
from .engine import Engine
from .ui import run_qt

def main():
    ap = argparse.ArgumentParser(description=APP)
    ap.add_argument("--source", help="(optional) 0 / rtsp://... / video.mp4")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--report", help="YYYYMMDD หรือ YYYYMMDD-YYYYMMDD")
    ap.add_argument("--train", choices=ZONE_ORDER, help="เทรน SVM จาก dataset/<zone>")
    ap.add_argument("--feature", default=None, help="hist | hog | hist+hog")
    a = ap.parse_args()
    cfg = load_cfg()
    if a.report:
        for d in parse_days(a.report):
            print(d, "->", make_daily_report(d, cfg) or "no data")
        return
    if a.train:
        r = train_zone(a.train, a.feature or cfg.get("svm_feature", "hist"), norm=cfg.get("svm_normalize", False))
        print(r if not r.get("ok") else f"{a.train}: val acc {r['val_acc'] * 100:.1f}%  counts {r['counts']}")
        return
    if a.source:
        cfg["source"] = a.source
    if a.headless:
        eng = Engine(cfg, lambda t, k="": print(t))
        if isinstance(eng.print_gate.forward_fn, __import__("print_count_verify").QueuedPdfPrinter):
            print("[print_verify] headless: PDF ที่ MATCH จะถูกเข้าคิวแต่ไม่พิมพ์ (ต้องใช้หน้าจอ Qt)")
        if eng.open_source(cfg["source"]):
            while not (eng.grab.is_file and eng.grab.ended):
                eng.step()
                time.sleep(0.005)
        print(f"END glass={eng.cnt.total} paper={eng.cnt.zones['paper'].total} "
              f"pallet={eng.cnt.zones['pallet'].total}")
        eng.shutdown()
        return
    app, w = run_qt(cfg)
    sys.exit(app.exec())
