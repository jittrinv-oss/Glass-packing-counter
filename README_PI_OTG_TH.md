# Pi USB OTG Print Gate — ดักงานพิมพ์ PCL ก่อนถึง Ricoh

```
[PC โปรแกรมนับ + เว็บฉลาก] ──USB (OTG)──► [Raspberry Pi] ──LAN 9100 / USB──► [Ricoh]
        ▲  GET /count (เลขบนจอ)                │
        └────────── LAN ───────────────────────┘  web/API :8080 (สถานะ + Re-check/Release/Discard)
```
คอมเห็น Pi เป็น "เครื่องพิมพ์ USB" → Pi ได้ข้อมูล **PCL ดิบ** ที่ driver Ricoh สร้าง → อ่านจำนวน → เทียบเลขบนจอ → ตรง = ส่ง Ricoh / ไม่ตรง = พักไว้

## 0. ฮาร์ดแวร์
| บอร์ด | พอร์ต OTG | หมายเหตุ |
|---|---|---|
| Pi Zero 2 W | micro-USB ที่เขียนว่า **USB** (ไม่ใช่ PWR) | ไฟเข้าทาง PWR · ต่อ LAN ผ่าน Wi-Fi |
| Pi 4 | **USB-C** (พอร์ตไฟ) | USB-C เป็นทั้งไฟและ data → ใช้สาย/ตัวแยก USB-C "power + data splitter" ให้ไฟจาก adapter, data ไปคอม · ต่อ Ricoh ทาง LAN หรือ USB-A ได้ |

Pi 3 / Pi 3B+ ใช้ไม่ได้ (ไม่มี USB device mode)

## 1. ติดตั้งบน Pi
```bash
scp -r pi_otg_gate pi@<pi-ip>:~/
ssh pi@<pi-ip>
cd ~/pi_otg_gate && sudo ./install_pi.sh
sudo reboot
```
แก้ `/opt/pi-print-gate/config_pi.json`:
| key | ตั้งเป็น |
|---|---|
| `screen_count_url` | `http://<IP PC โปรแกรมนับ>:8765/count` |
| `gadget.output` | `tcp://<IP เครื่อง Ricoh ตรง>:9100` หรือ `/dev/usb/lp0` (ต่อ USB) — ไม่ใช่ชื่อแชร์ `\\172.18.73.2\...` |
| `test_mode` | `true` ช่วงทดสอบ (งานที่ผ่านเก็บใน `print_spool/out` ไม่พิมพ์) |
| `api.token` | รหัสสำหรับปุ่ม Release/Discard (แนะนำตั้ง) |

แล้ว `sudo systemctl restart pi-print-gate` · ดู log `journalctl -u pi-print-gate -f`

## 2. ฝั่ง PC (Windows)
1. เสียบสาย USB จากพอร์ต OTG ของ Pi เข้าคอม → Windows เห็นอุปกรณ์ **PiGate Print Gate** (USB Printing Support) และสร้าง port `USB001/USB002…`
2. Settings → Printers → **Add a printer manually** → *Use an existing port* → เลือก `USB00x (Virtual printer port for USB)`
3. เลือก driver **Ricoh PCL6** รุ่นเดียวกับเครื่องจริง (ห้ามใช้ PostScript / XPS) → ตั้งชื่อ `Ricoh via PiGate`
4. Printer properties → Ports → **ยกเลิก Enable bidirectional support**
5. ในโปรแกรมนับ: `python tools/merge_print_config.py --remote http://<pi-ip>:8080` แล้วเปิดโปรแกรมใหม่
   - การ์ด PRINT CHECK จะแสดงผลจาก Pi + ปุ่ม Re-check/Release/Discard
   - โปรแกรมเปิด port 8765 ให้ Pi อ่านเลขบนจอ (อนุญาตใน Windows Firewall)
6. สั่งพิมพ์ฉลากจากเว็บ → เลือกเครื่อง `Ricoh via PiGate`

## 3. ขั้นแรกที่ต้องทำ: เช็กว่า driver ส่ง "30 PCS" เป็นข้อความหรือไม่
```bash
cd /opt/pi-print-gate
sudo systemctl stop pi-print-gate
sudo python3 pi_print_gate.py --capture --screen-fixed 30     # สั่งพิมพ์ฉลาก 1 ใบจาก PC แล้ว Ctrl+C
python3 pi_print_gate.py --inspect captures/<ไฟล์>.pxl --screen 30
```
- เห็น `PCL XL text runs` มี `'30'` `'PCS'` และ `RESULT count=30` → ใช้ได้เลย
- text runs เป็นตัวอักษรเพี้ยน / 0 run → driver ส่งเป็น font รหัสเฉพาะหรือเป็นภาพ → ทางเลือก:
  1. ใน driver Ricoh: ตั้ง *TrueType font → Download as Outline/Bitmap* หรือ *Use printer fonts / substitute* แล้วจับใหม่
  2. เปิด `external_text` (ติดตั้ง GhostPCL `gpcl6` + `sudo ./install_pi.sh --ocr`) เพื่อแปลง PCL → ข้อความ/OCR
  3. ส่งไฟล์ใน `captures/` มาวิเคราะห์

## 4. การทำงาน
- แยกงาน: เจอ `@PJL EOJ` + UEL = จบงาน หรือเงียบเกิน `job_idle_sec` (3 วินาที)
- MATCH → ส่ง Ricoh ทั้งไฟล์ (byte เดิม ไม่แก้ข้อมูล)
- MISMATCH / HOLD → `print_spool/hold/` รอ Re-check / Release / Discard (ที่การ์ดในโปรแกรมนับ หรือเว็บ `http://<pi-ip>:8080`)
- PC โปรแกรมนับปิด/ต่อไม่ได้ → **HOLD ทุกงาน** (ไม่ปล่อยโดยไม่ได้ตรวจ)
- Log: `/opt/pi-print-gate/logs/print_verify_YYYYMMDD.csv`
- หมายเหตุ: คอมจะเห็นว่างาน "พิมพ์เสร็จ" ทันทีที่ Pi รับครบ แม้ Pi จะพักงานไว้ — ให้ดูสถานะที่การ์ด PRINT CHECK

## 5. ทดสอบโดยไม่มี Pi
`python3 tools/test_pi_gate_sim.py` (Linux) — FIFO แทน USB, TCP server แทน Ricoh, HTTP แทนโปรแกรมนับ
