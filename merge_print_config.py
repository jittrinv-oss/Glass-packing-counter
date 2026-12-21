# -*- coding: utf-8 -*-
"""เพิ่ม/อัปเดต section "print_verify" ใน config.json เดิม (ไม่แตะ ROI/ค่าอื่น)  + สำรองไฟล์เดิมก่อน
ใช้:  python tools/merge_print_config.py              (เติมเฉพาะ key ที่ยังไม่มี)
      python tools/merge_print_config.py --live       (ตั้ง test_mode=false = พิมพ์จริง)
      python tools/merge_print_config.py --remote http://192.168.1.60:8080   (ใช้ Pi USB OTG gate ตัดสิน, จอนี้แสดงผล)
      python tools/merge_print_config.py --local      (กลับมาใช้ pdf_watch บน PC)
"""
import json, os, shutil, sys
from datetime import datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import print_count_verify as pcv

p = os.path.join(ROOT, "config.json")
cfg = {}
if os.path.exists(p):
    shutil.copy(p, p + f".bak_{datetime.now():%Y%m%d_%H%M%S}")
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
cfg["print_verify"] = pcv.load_print_cfg(cfg)
if "--live" in sys.argv:
    cfg["print_verify"]["test_mode"] = False
if "--test" in sys.argv:
    cfg["print_verify"]["test_mode"] = True
if "--remote" in sys.argv:
    url = sys.argv[sys.argv.index("--remote") + 1]
    cfg["print_verify"]["transport"] = "remote"
    cfg["print_verify"]["remote_gate"]["url"] = url.rstrip("/")
if "--local" in sys.argv:
    cfg["print_verify"]["transport"] = "pdf_watch"
with open(p, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)
pv = cfg["print_verify"]
print(f"updated {p}\n  transport={pv['transport']}  test_mode={pv['test_mode']}  "
      f"screen_count_source={pv['screen_count_source']}")
if pv["transport"] == "remote":
    print(f"  Pi gate = {pv['remote_gate']['url']}   count server port {pv['count_server']['port']} "
          f"(Pi config: screen_count_url = http://<IP เครื่องนี้>:{pv['count_server']['port']}/count)")
else:
    print(f"  watch={pv['pdf_watch']['dir']} {pv['pdf_watch']['patterns']}")
