# -*- coding: utf-8 -*-
"""
ปรับ Glass Packing Counter v2.3 ให้เป็น "Pi ตัวเดียวจบ" : โปรแกรมนับ + USB OTG print gate + Pop-up บนจอ Pi
รันในโฟลเดอร์โปรแกรมนับ (ที่มี glass_pack_counter.py):
    python3 apply_pi_allinone.py --printer tcp://<IP Ricoh>:9100        (ทดสอบ: test_mode = true)
    python3 apply_pi_allinone.py --printer tcp://<IP Ricoh>:9100 --live (พิมพ์จริง)
รันซ้ำได้ (ไม่แก้ซ้ำ) และสำรองไฟล์ก่อนแก้
"""
import argparse, json, os, shutil, sys
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")


def backup(p):
    if os.path.exists(p):
        shutil.copy(p, f"{p}.bak_{STAMP}")


def patch_panel():
    p = os.path.join(ROOT, "packing_counter", "print_panel.py")
    raw = open(p, encoding="utf-8", newline="").read()
    nl = "\r\n" if "\r\n" in raw else "\n"
    s = raw.replace("\r\n", "\n")
    if "PrintPopup" in s:
        print("print_panel.py : already patched")
        return
    a1 = "import print_count_verify as pcv\n"
    a2 = "        gate.on_screen_change()\n\n    refresh()\n    return w, refresh"
    if s.count(a1) != 1 or s.count(a2) != 1:
        sys.exit("print_panel.py ไม่ใช่รุ่น v2.3 (หา anchor ไม่เจอ) - ไม่ได้แก้อะไร")
    s = s.replace(a1, a1 + "\nfrom .print_popup import PrintPopup\n")
    s = s.replace(a2, "        gate.on_screen_change()\n"
                      "        popup.update(gate.snapshot())          # Pop-up บนจอเครื่องนี้ (Pi)\n\n"
                      "    popup = PrintPopup(main, gate, P)\n"
                      "    refresh()\n    return w, refresh")
    backup(p)
    open(p, "w", encoding="utf-8", newline="").write(s.replace("\n", nl))
    print("print_panel.py : popup added")


def patch_config(a):
    sys.path.insert(0, ROOT)
    import print_count_verify as pcv
    p = os.path.join(ROOT, "config.json")
    cfg = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    backup(p)
    pv = pcv.load_print_cfg(cfg)
    pv["transport"] = "gadget"                         # อ่าน /dev/g_printer0 ในโปรแกรมนับเอง
    if a.printer:
        pv["gadget"]["output"] = a.printer
    pv["test_mode"] = bool(a.live is False)
    pv.setdefault("popup", {})
    from packing_counter.print_popup import DEFAULT_POPUP
    pv["popup"] = dict(DEFAULT_POPUP, **pv["popup"])
    if a.fullscreen:
        pv["popup"]["fullscreen"] = True
    pv["count_server"]["enabled"] = False              # ไม่ต้องมีโปรแกรมบน PC
    cfg["print_verify"] = pv
    json.dump(cfg, open(p, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"config.json    : transport=gadget  in={pv['gadget']['input']}  out={pv['gadget']['output']}  "
          f"test_mode={pv['test_mode']}  popup={pv['popup']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--printer", help="tcp://<IP Ricoh>:9100  หรือ /dev/usb/lp0")
    ap.add_argument("--live", action="store_true", help="พิมพ์จริง (test_mode=false)")
    ap.add_argument("--fullscreen", action="store_true", help="pop-up เต็มจอ")
    a = ap.parse_args()
    if not os.path.exists(os.path.join(ROOT, "glass_pack_counter.py")):
        sys.exit("วางไฟล์นี้ในโฟลเดอร์โปรแกรมนับ (ที่มี glass_pack_counter.py)")
    patch_panel()
    patch_config(a)
    print("เสร็จ - เปิดโปรแกรมนับใหม่")
