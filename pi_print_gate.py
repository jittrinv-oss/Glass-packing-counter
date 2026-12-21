#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pi Print Gate (USB OTG)  -  คอม ──USB──► Raspberry Pi (เป็นเครื่องพิมพ์ USB) ──► Ricoh
  1. คอมสั่งพิมพ์ไปเครื่องพิมพ์ "Ricoh via PiGate" (driver PCL6 ของ Ricoh, port USB00x)
  2. Pi รับ PCL ทาง /dev/g_printer0  แยกเป็นงาน (PJL EOJ / เงียบ)
  3. อ่านจำนวน (เช่น "30 PCS") จาก PCL  +  ถาม screen_count จากโปรแกรมนับบน PC (HTTP /count)
  4. MATCH -> ส่งต่อเครื่องพิมพ์ (tcp://IP:9100 หรือ /dev/usb/lp0)   MISMATCH/HOLD -> พักใน print_spool/hold
  5. หน้าเว็บ http://<pi>:8080  +  การ์ด PRINT CHECK ในโปรแกรมนับ (transport = remote)

ใช้:
  python3 pi_print_gate.py                      รันตาม config_pi.json
  python3 pi_print_gate.py --capture            เก็บ PCL ดิบทุกงานไว้ captures/ (ใช้ตรวจว่า driver ส่งข้อความอ่านได้ไหม)
  python3 pi_print_gate.py --inspect job.pxl --screen 30     ทดสอบไฟล์ PCL ที่เก็บไว้
  python3 pi_print_gate.py --screen-fixed 30    ไม่ถามโปรแกรมนับ ใช้เลขนี้ (ทดสอบ)
"""
import argparse
import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import print_count_verify as pcv  # noqa: E402


def load(path):
    cfg = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    pv = pcv.load_print_cfg(cfg)
    pv["transport"] = pv.get("transport") or "gadget"
    return {"print_verify": pv}


def main():
    ap = argparse.ArgumentParser(description="Raspberry Pi USB OTG print gate (PCL count check)")
    ap.add_argument("--config", default=os.path.join(HERE, "config_pi.json"))
    ap.add_argument("--capture", action="store_true", help="save raw print data of every job to captures/")
    ap.add_argument("--inspect", help="analyse a saved print file and exit")
    ap.add_argument("--screen", help="(with --inspect) screen count to compare")
    ap.add_argument("--screen-fixed", type=int, help="use a fixed screen count instead of the counter PC")
    ap.add_argument("--live", action="store_true", help="override test_mode=false (really print)")
    a = ap.parse_args()

    cfg = load(a.config)
    pv = cfg["print_verify"]
    if a.inspect:
        data = open(a.inspect, "rb").read()
        print(f"file   : {a.inspect}  {len(data)} bytes  format={pcv.detect_format(data)}")
        runs = pcv.pclxl_text_runs(data)
        print(f"PCL XL text runs: {len(runs)}")
        for fnt, t in runs[:120]:
            print(f"   [{fnt}] {t!r}")
        ps = pcv.PrintCountParser(pv)
        for i, t in enumerate(ps.texts(data)):
            print(f"--- text #{i} (first 400 chars) ---\n{pcv.clean_snippet(t, 400)}")
        ex = ps.extract(data)
        print(f"RESULT : count={ex.count} ok={ex.ok} rule={ex.rule!r} reason={ex.reason!r}\n"
              f"         snippet={ex.snippet!r}")
        if a.screen is not None:
            g = pcv.PrintGate(dict(pv, transport="none"), lambda: a.screen, forward_fn=False)
            r = g.decide(data, {"source": a.inspect})
            print(f"DECIDE : screen={r.screen_count} print={r.print_count} -> {r.status} allow={r.allow_print}")
        return

    if a.capture:
        pv["capture_raw"] = True
    if a.live:
        pv["test_mode"] = False
    if a.screen_fixed is not None:
        screen_fn = lambda: a.screen_fixed  # noqa: E731
        src = f"fixed {a.screen_fixed}"
    elif pv.get("screen_count_url"):
        screen_fn = pcv.HttpScreenCount(pv["screen_count_url"], pv.get("screen_count_token", ""),
                                        pv.get("screen_count_timeout_sec", 2.0))
        src = pv["screen_count_url"]
    else:
        screen_fn = lambda: None  # noqa: E731
        src = "NOT SET (every job -> HOLD)"

    gate = pcv.PrintGate(cfg, screen_fn, notify=lambda t, k="info": print(f"[{k}] {t}", flush=True))
    out = pv["gadget"]["output"] if pv["transport"] == "gadget" else pv["transport"]
    print(f"Pi Print Gate  transport={pv['transport']}  in={pv['gadget']['input']}  out={out}\n"
          f"  test_mode={pv['test_mode']} (True = save to print_spool/out, not printer)  capture={pv['capture_raw']}\n"
          f"  screen_count <- {src}", flush=True)
    gate.start()
    api = None
    if (pv.get("api") or {}).get("enabled", True):
        try:
            api = pcv.GateApiServer(gate).start()
            print(f"  web/API  http://0.0.0.0:{pv['api'].get('port', 8080)}/", flush=True)
        except OSError as e:
            print(f"  web/API error: {e}", flush=True)

    stop = {"v": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(v=True))
    try:
        while not stop["v"]:
            time.sleep(1.0)
            gate.on_screen_change()
            t = gate.transport
            if t and not t.alive():
                print("[warn] transport stopped -> restart", flush=True)
                gate.start()
    except KeyboardInterrupt:
        pass
    finally:
        gate.stop()
        if api:
            api.stop()


if __name__ == "__main__":
    main()
