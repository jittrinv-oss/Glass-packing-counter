#!/bin/bash
# ติดตั้ง Pi Print Gate  (Raspberry Pi OS Bookworm)
#   sudo ./install_pi.sh            ติดตั้ง + เปิด OTG + service อัตโนมัติ
#   sudo ./install_pi.sh --ocr      + tesseract-ocr (ใช้กับ external_text)
set -e
[ "$EUID" -eq 0 ] || { echo "ใช้ sudo ./install_pi.sh"; exit 1; }
SRC=$(cd "$(dirname "$0")" && pwd)
DST=/opt/pi-print-gate
CFGTXT=/boot/firmware/config.txt; [ -f $CFGTXT ] || CFGTXT=/boot/config.txt

echo "== 1) copy files -> $DST"
mkdir -p $DST
cp -r "$SRC"/pi_print_gate.py "$SRC"/print_count_verify.py "$SRC"/setup_otg_printer.sh "$SRC"/tools $DST/
[ -f $DST/config_pi.json ] && echo "   keep existing config_pi.json" || cp "$SRC"/config_pi.json $DST/
chmod +x $DST/*.sh $DST/pi_print_gate.py

echo "== 2) packages"
apt-get update -y >/dev/null || true
apt-get install -y python3 >/dev/null
[ "$1" = "--ocr" ] && apt-get install -y tesseract-ocr || true

echo "== 3) enable USB device (OTG) mode: $CFGTXT"
if ! grep -q "^dtoverlay=dwc2" $CFGTXT; then
  printf "\n[all]\ndtoverlay=dwc2,dr_mode=peripheral\n" >> $CFGTXT; NEED_REBOOT=1
fi
grep -q "^dwc2" /etc/modules || { echo dwc2 >> /etc/modules; NEED_REBOOT=1; }
grep -q "^libcomposite" /etc/modules || echo libcomposite >> /etc/modules

echo "== 4) systemd services"
cat > /etc/systemd/system/otg-printer-gadget.service <<UNIT
[Unit]
Description=USB OTG printer gadget (/dev/g_printer0)
After=sys-kernel-config.mount
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$DST/setup_otg_printer.sh
ExecStop=$DST/setup_otg_printer.sh stop
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/pi-print-gate.service <<UNIT
[Unit]
Description=Pi Print Gate (PCL count check)
After=otg-printer-gadget.service network-online.target
Wants=network-online.target
Requires=otg-printer-gadget.service
[Service]
WorkingDirectory=$DST
ExecStart=/usr/bin/python3 $DST/pi_print_gate.py
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable otg-printer-gadget.service pi-print-gate.service

echo
echo "เสร็จ  แก้ค่าใน $DST/config_pi.json  (screen_count_url, gadget.output, test_mode)"
if [ -n "$NEED_REBOOT" ]; then echo ">>> ต้อง reboot 1 ครั้ง:  sudo reboot"; else systemctl restart otg-printer-gadget pi-print-gate; fi
echo "ดู log:  journalctl -u pi-print-gate -f      หน้าเว็บ:  http://$(hostname -I | awk '{print $1}'):8080"
