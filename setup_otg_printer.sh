#!/bin/bash
# สร้าง USB printer gadget (configfs) -> /dev/g_printer0
#   sudo ./setup_otg_printer.sh        สร้าง
#   sudo ./setup_otg_printer.sh stop   ลบ
# เปลี่ยนชื่อที่ Windows เห็นได้ใน /etc/default/pigate  เช่น  PNP="MFG:RICOH;MDL:<รุ่น>;CMD:PCL,PJL,PCLXL;CLS:PRINTER;"
set -e
G=/sys/kernel/config/usb_gadget/pigate
PNP="MFG:PiGate;MDL:Print Gate;CMD:PCL,PJL,PCLXL;CLS:PRINTER;DES:Pi Print Gate;"
[ -f /etc/default/pigate ] && . /etc/default/pigate

if [ "$1" = "stop" ]; then
  [ -d $G ] || exit 0
  echo "" > $G/UDC 2>/dev/null || true
  rm -f $G/configs/c.1/printer.usb0
  rmdir $G/configs/c.1/strings/0x409 $G/configs/c.1 $G/functions/printer.usb0 $G/strings/0x409 $G 2>/dev/null || true
  echo "gadget removed"; exit 0
fi

modprobe libcomposite
mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
if [ -d $G ] && [ -n "$(cat $G/UDC 2>/dev/null)" ]; then echo "gadget already active"; ls -l /dev/g_printer*; exit 0; fi
mkdir -p $G && cd $G
echo 0x0525 > idVendor
echo 0xa4a8 > idProduct
echo 0x0100 > bcdDevice
echo 0x0200 > bcdUSB
mkdir -p strings/0x409
SERIAL=$(awk '/Serial/{print $3}' /proc/cpuinfo); [ -z "$SERIAL" ] && SERIAL=0001
echo "$SERIAL"    > strings/0x409/serialnumber
echo "PiGate"     > strings/0x409/manufacturer
echo "Print Gate" > strings/0x409/product
mkdir -p functions/printer.usb0
echo "$PNP" > functions/printer.usb0/pnp_string
echo 10     > functions/printer.usb0/q_len
mkdir -p configs/c.1/strings/0x409
echo "Printer" > configs/c.1/strings/0x409/configuration
echo 100       > configs/c.1/MaxPower
ln -sf functions/printer.usb0 configs/c.1/
UDC=$(ls /sys/class/udc | head -n1)
[ -z "$UDC" ] && { echo "ERROR: no UDC - ต้องมี dtoverlay=dwc2,dr_mode=peripheral แล้ว reboot"; exit 1; }
echo "$UDC" > UDC
sleep 1
chmod 666 /dev/g_printer0 2>/dev/null || true
echo "gadget active on $UDC"; ls -l /dev/g_printer*
