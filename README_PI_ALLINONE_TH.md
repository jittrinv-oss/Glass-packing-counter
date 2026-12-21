# Add-on v2.4 — Pi ตัวเดียวจบ + Pop-up บนจอ Pi (ใช้ต่อจาก v2.3)

```
PC (เว็บฉลาก) ──USB OTG──► Raspberry Pi [โปรแกรมนับ + กล้อง + gate + จอ/Pop-up] ──LAN 9100──► Ricoh
```
PC ไม่ต้องลงโปรแกรม — แค่เพิ่มเครื่องพิมพ์ที่ใช้ driver Ricoh PCL6 เดิมบนพอร์ต USB ของ Pi

## ไฟล์ (แตกทับโฟลเดอร์โปรแกรมนับ v2.3 บน Pi)
| ไฟล์ | หน้าที่ |
|---|---|
| `packing_counter/print_popup.py` | ใหม่ — Pop-up บนจอ Pi (MISMATCH/HOLD ค้างจนกว่าจะกดปุ่ม, MATCH ปิดเองใน 3 วิ) |
| `apply_pi_allinone.py` | ใหม่ — แก้ `print_panel.py` (เพิ่ม 3 บรรทัด) + ตั้ง `config.json` เป็น transport `gadget` (สำรองไฟล์ก่อน, ROI ไม่หาย) |
| `pi_otg_gate/setup_allinone_pi.sh` | ใหม่ — เปิด OTG, service gadget, ปิด `pi-print-gate.service`, ตั้ง autostart โปรแกรมนับ |
| `pi_otg_gate/setup_otg_printer.sh` | แก้ — อ่านชื่อเครื่องพิมพ์ (PNP) จาก `/etc/default/pigate` ได้ |

## ติดตั้ง (บน Pi)
```bash
cd ~/glass_pack_counter            # โฟลเดอร์โปรแกรมนับ v2.3
unzip -o ~/PiAllInOne_Popup_addon.zip
sudo ./pi_otg_gate/setup_allinone_pi.sh tcp://<IP เครื่อง Ricoh>:9100
sudo reboot
```
ทดสอบเสร็จแล้วค่อยเปิดพิมพ์จริง: `python3 apply_pi_allinone.py --printer tcp://<IP>:9100 --live`
(ใส่ `--fullscreen` ถ้าต้องการ Pop-up เต็มจอ)

## ฝั่ง PC (ตั้งค่า ไม่ต้องลงโปรแกรม)
1. เสียบสาย USB จากพอร์ต OTG ของ Pi → Windows เห็น *Print Gate* และสร้างพอร์ต `USB00x`
2. Add a printer manually → Use an existing port `USB00x` → driver **Ricoh PCL6** ที่มีอยู่แล้ว → ชื่อ `Ricoh via PiGate`
3. Printer properties → Ports → ยกเลิก *Enable bidirectional support*

## ตั้งค่า Pop-up  (`config.json → print_verify → popup`)
`enabled`, `on_match` (เด้งเขียวตอนตรง), `match_close_sec`, `beep`, `fullscreen`, `always_on_top`
