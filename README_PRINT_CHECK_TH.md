# Glass Packing Counter v2.2 — Print Check (ตรวจจำนวนก่อนพิมพ์ฉลาก)

## ไฟล์ในชุดนี้
| ไฟล์ | สถานะ | หน้าที่ |
|---|---|---|
| `print_count_verify.py` | ใหม่ | อ่านจำนวนจากงานพิมพ์ (PDF/PCL/PS/ZPL/text) → เทียบกับจอ → MATCH ส่งพิมพ์ / MISMATCH-HOLD พักงาน → log CSV |
| `packing_counter/print_panel.py` | ใหม่ | การ์ด PRINT CHECK บนจอ + พิมพ์ PDF ที่ผ่านไป Ricoh (Qt main thread) |
| `core.py` | แก้ | เพิ่ม `last_batch_count` (เลข batch ที่เพิ่งปิด) + เติม `print_verify` ลง config อัตโนมัติ |
| `packing_counter/engine.py` | แก้ | สร้าง `PrintGate`, ฟังก์ชัน `screen_count()`, หยุด gate ตอนปิดโปรแกรม |
| `packing_counter/ui.py` | แก้ | เพิ่มการ์ด PRINT CHECK ฝั่งขวา + เรียก refresh ทุก tick |
| `packing_counter/cli.py` | แก้ | แจ้งเตือนโหมด headless (PDF ที่ผ่านจะไม่ถูกพิมพ์เพราะไม่มีหน้าจอ Qt) |
| `packing_counter/__init__.py` | แก้ | ชื่อเวอร์ชัน v2.2 |
| `glass_pack_counter.py`, `synthetic_test.py`, `__main__.py` | ไม่แก้ | เหมือนเดิม |
| `tools/merge_print_config.py` | ใหม่ | เพิ่ม section `print_verify` ลง config.json เดิม (สำรองไฟล์ก่อน, ไม่แตะ ROI) |
| `tools/test_print_verify.py` | ใหม่ | self-test parser / gate / PDF watcher |
| `examples/config_print_verify_example.json` | ใหม่ | ค่า config ทั้งหมดพร้อม default |
| `examples/cctv_ct_integration.py` | ใหม่ | ตัวอย่างต่อเข้ากับโปรแกรม loop เดี่ยว (เช่น cctv_ct.py) |

## ติดตั้ง (Windows)
1. ปิดโปรแกรมเดิม แล้ว **สำรองโฟลเดอร์โปรแกรม**
2. คัดลอกไฟล์ทั้งหมดในชุดนี้ทับโฟลเดอร์โปรแกรม (**ไม่มี config.json ในชุด** — ROI เดิมไม่หาย)
3. ติดตั้งไลบรารีอ่าน PDF:  `pip install pypdf pypdfium2`
4. `python tools/merge_print_config.py`  (เพิ่ม `print_verify` ลง config.json — ค่าเริ่มต้น **TEST mode**)
5. ทดสอบ: `python tools/test_print_verify.py` ต้องขึ้น `ALL PASS`
6. เปิดโปรแกรมตามปกติ (`glass_pack_counter.py`) — จะเห็นการ์ด **PRINT CHECK** ด้านขวา

## ใช้งาน
1. นับกระจกตามปกติ
2. ในเว็บ ให้ **ดาวน์โหลด PDF** ฉลาก (ไม่กด Print ตรง) ลง Downloads ชื่อไฟล์ตรง `*Kanban*ControlCard*.pdf`
3. โปรแกรมอ่าน `xx PCS` → เทียบกับ Screen Count
   - **MATCH** (เขียว): TEST = บันทึกลง `print_spool/out`, LIVE = พิมพ์ไป Ricoh
   - **MISMATCH** (แดง) / **HOLD** (เหลือง): พักงานไว้ `print_spool/hold`
4. ปุ่ม: **Re-check** (ตรวจใหม่หลังแก้เลขบนจอ) · **Release** (ปล่อยแบบยืนยัน, log ว่า override) · **Discard** (ทิ้งงาน)
5. Log: `logs/print_verify_YYYYMMDD.csv`

## Screen Count มาจากไหน (`screen_count_source`)
- `auto` (ค่าเริ่มต้น): ใช้ BATCH ปัจจุบันถ้า > 0 · ถ้า auto new batch รีเซ็ตเป็น 0 แล้ว → ใช้เลข batch ที่เพิ่งปิด
- `batch` / `last_batch` / `total`: บังคับใช้ค่านั้น

## เปลี่ยนเป็นพิมพ์จริง
`python tools/merge_print_config.py --live`  แล้วเปิดโปรแกรมใหม่ (การ์ดขึ้น LIVE) · ตั้ง `printer_name` ถ้ามีหลายเครื่อง

## โหมด Raspberry Pi USB OTG (ดัก PCL)
ดู `pi_otg_gate/README_PI_OTG_TH.md` — Pi เป็นเครื่องพิมพ์ USB ระหว่างคอมกับ Ricoh, อ่านจำนวนจาก PCL ก่อนส่งต่อ
ฝั่งโปรแกรมนับ: `python tools/merge_print_config.py --remote http://<pi-ip>:8080`

## ข้อจำกัด
- ทดสอบแล้ว: parser, gate, PDF watcher, integration ระดับ Engine (Linux)
- ทดสอบแล้ว (จำลอง): Pi gate ทั้งระบบด้วย FIFO + fake printer + count server (`pi_otg_gate/tools/test_pi_gate_sim.py`)
- ยังไม่ได้ทดสอบ: หน้าจอ Qt บน Windows จริง, Pi + สาย OTG จริง, PCL จาก driver Ricoh จริง, การพิมพ์ไป Ricoh จริง
