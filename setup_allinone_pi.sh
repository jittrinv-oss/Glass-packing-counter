#!/bin/bash
# Pi ตัวเดียวจบ: โปรแกรมนับ + USB OTG print gate + Pop-up บนจอ Pi   (PC ไม่ต้องลงโปรแกรม)
#   cd <โฟลเดอร์โปรแกรมนับ>
#   sudo ./pi_otg_gate/setup_allinone_pi.sh tcp://<IP Ricoh>:9100
set -e
[ "$EUID" -eq 0 ] || { echo "ใช้ sudo"; exit 1; }
PRN="$1"; [ -n "$PRN" ] || { echo "ระบุเครื่องพิมพ์ เช่น tcp://192.168.1.20:9100"; exit 1; }
APP=$(cd "$(dirname "$0")/.." && pwd)
USR=${SUDO_USER:-pi}; HOMEU=$(getent passwd "$USR" | cut -d: -f6)
CFGTXT=/boot/firmware/config.txt; [ -f $CFGTXT ] || CFGTXT=/boot/config.txt
[ -f "$APP/glass_pack_counter.py" ] || { echo "ไม่พบ $APP/glass_pack_counter.py"; exit 1; }

echo "== 1) USB device mode (dwc2)"
grep -q "^dtoverlay=dwc2" $CFGTXT || { printf "\n[all]\ndtoverlay=dwc2,dr_mode=peripheral\n" >> $CFGTXT; REBOOT=1; }
grep -q "^dwc2" /etc/modules || { echo dwc2 >> /etc/modules; REBOOT=1; }
grep -q "^libcomposite" /etc/modules || echo libcomposite >> /etc/modules

echo "== 2) printer gadget service"
chmod +x "$APP/pi_otg_gate/setup_otg_printer.sh"
cat > /etc/systemd/system/otg-printer-gadget.service <<UNIT
[Unit]
Description=USB OTG printer gadget (/dev/g_printer0)
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$APP/pi_otg_gate/setup_otg_printer.sh
ExecStop=$APP/pi_otg_gate/setup_otg_printer.sh stop
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable otg-printer-gadget.service
if systemctl list-unit-files | grep -q "^pi-print-gate.service"; then
  echo "   ปิด pi-print-gate.service (ห้ามอ่าน /dev/g_printer0 สองโปรแกรมพร้อมกัน)"
  systemctl disable --now pi-print-gate.service || true
fi

echo "== 3) ปรับโปรแกรมนับ + config"
PY=/usr/bin/python3
for v in "$APP/.venv/bin/python" "$APP/venv/bin/python"; do [ -x "$v" ] && PY="$v" && break; done
sudo -u "$USR" "$PY" "$APP/apply_pi_allinone.py" --printer "$PRN"

echo "== 4) เปิดโปรแกรมนับอัตโนมัติเมื่อเข้า desktop"
mkdir -p "$HOMEU/.config/autostart"
cat > "$HOMEU/.config/autostart/glass-pack-counter.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Glass Packing Counter
Exec=env QT_QPA_PLATFORM=xcb $PY $APP/glass_pack_counter.py
Path=$APP
X-GNOME-Autostart-enabled=true
DESK
chown -R "$USR": "$HOMEU/.config/autostart"

echo
echo "เสร็จ  (test_mode = true: งานที่ผ่านเก็บใน print_spool/out ยังไม่พิมพ์จริง)"
echo "พิมพ์จริง:  $PY $APP/apply_pi_allinone.py --printer $PRN --live"
[ -n "$REBOOT" ] && echo ">>> ต้อง reboot:  sudo reboot" || systemctl restart otg-printer-gadget
