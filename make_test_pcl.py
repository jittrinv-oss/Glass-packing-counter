# -*- coding: utf-8 -*-
"""สร้างไฟล์ PCL ทดสอบ (จำลองงานจาก driver)  python make_test_pcl.py 30 out_dir"""
import os, struct, sys

UEL = b"\x1b%-12345X"


def _ub_arr(b):
    return bytes([0xC8, 0xC1]) + struct.pack("<H", len(b)) + b


def _u16_arr(s):
    return bytes([0xC9, 0xC1]) + struct.pack("<H", len(s)) + b"".join(struct.pack("<H", ord(c)) for c in s)


def pclxl(items, wide=False, remap=None, copies=1):
    """items=[(x, y, text)]  wide=True -> uint16 text, remap=dict char->code (จำลอง font ที่ driver จัดรหัสใหม่)"""
    a = lambda i: bytes([0xF8, i])
    ops = bytearray()
    ops += bytes([0xD1]) + struct.pack("<HH", 600, 600) + a(0x89) + bytes([0xC0, 0]) + a(0x86) + bytes([0x41])
    ops += bytes([0xC0, 0]) + a(0x88) + bytes([0xC0, 1]) + a(0x82) + bytes([0x48])
    ops += bytes([0xC0, 0]) + a(0x28) + bytes([0xC0, 2]) + a(0x25) + bytes([0x43])
    ops += _ub_arr(b"Arial           ") + a(0xA8) + bytes([0xC5]) + struct.pack("<f", 50.0) + a(0xA2)
    ops += bytes([0xC1]) + struct.pack("<H", 629) + a(0xA9) + bytes([0x6F])
    for x, y, t in items:
        ops += bytes([0xD1]) + struct.pack("<HH", x * 5, y * 5) + a(0x4C) + bytes([0x6B])
        if remap:
            t = "".join(chr(remap.get(c, 0x20)) for c in t)
        ops += (_u16_arr(t) if wide else _ub_arr(t.encode("latin-1"))) + a(0xAB) + bytes([0xA8])
    # embedded data block (เช่น ReadChar) - ต้องถูกข้ามได้
    ops += bytes([0xFB, 6]) + b"\x1b30PCS" + bytes([0xC1]) + struct.pack("<H", copies) + a(0x31) + bytes([0x44])
    ops += bytes([0x49, 0x42])
    return (UEL + f"@PJL JOB NAME=\"Label\"\r\n@PJL SET QTY={copies}\r\n@PJL ENTER LANGUAGE = PCLXL\r\n".encode()
            + b") HP-PCL XL;3;0;Comment test\n" + bytes(ops)
            + UEL + b"@PJL EOJ NAME=\"Label\"\r\n" + UEL)


def pcl5(items, copies=1):
    body = b"\x1bE\x1b&l0O\x1b(s0p12h10v0s0b3T"
    for x, y, t in items:
        body += f"\x1b*p{x * 5}x{y * 5}Y".encode() + t.encode("latin-1")
    return (UEL + f"@PJL JOB\r\n@PJL SET QTY={copies}\r\n@PJL ENTER LANGUAGE=PCL\r\n".encode() + body + b"\x0c\x1bE"
            + UEL + b"@PJL EOJ\r\n" + UEL)


def label(qty):
    return [(40, 60, "LINE"), (40, 90, "HD"), (60, 500, "EODC075"), (330, 500, "E312"), (400, 500, "0116"),
            (460, 520, "3.10 mm."), (540, 515, str(qty)), (545, 540, "PCS"), (60, 600, "04/10/2019"),
            (330, 580, "ATS-02"), (420, 580, "10")]


if __name__ == "__main__":
    q = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    d = sys.argv[2] if len(sys.argv) > 2 else "."
    os.makedirs(d, exist_ok=True)
    for name, data in ((f"label_{q}_pclxl.prn", pclxl(label(q))), (f"label_{q}_pclxl_u16.prn", pclxl(label(q), True)),
                       (f"label_{q}_pcl5.prn", pcl5(label(q)))):
        open(os.path.join(d, name), "wb").write(data)
        print(os.path.join(d, name), len(data))
