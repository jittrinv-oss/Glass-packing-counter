# -*- coding: utf-8 -*-
"""จำลองทั้งระบบบนเครื่องเดียว (ไม่ต้องมี Pi):  FIFO แทน /dev/g_printer0, TCP server แทน Ricoh, HTTP count server แทนโปรแกรมนับ
python tools/test_pi_gate_sim.py"""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.dirname(HERE)
sys.path.insert(0, PI)
sys.path.insert(0, HERE)
import print_count_verify as pcv
import make_test_pcl as mk

work = tempfile.mkdtemp(prefix="pigate_")
for f in ("pi_print_gate.py", "print_count_verify.py"):
    shutil.copy(os.path.join(PI, f), work)
fifo = os.path.join(work, "g_printer0")
os.mkfifo(fifo)

# fake Ricoh  (RAW 9100)
printed = []
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind(("127.0.0.1", 0)); srv.listen(5)
PPORT = srv.getsockname()[1]
def printer():
    while True:
        c, _ = srv.accept(); buf = b""
        while True:
            d = c.recv(65536)
            if not d: break
            buf += d
        printed.append(buf); c.close()
threading.Thread(target=printer, daemon=True).start()

# fake counter PC
screen = {"v": 5}
cs = pcv.CountServer(lambda: {"screen_count": screen["v"]}, {"host": "127.0.0.1", "port": 0}).start()
CPORT = cs.httpd.server_address[1]
APIPORT = 18000 + os.getpid() % 1000
cfg = {"print_verify": {"transport": "gadget", "test_mode": False,
       "gadget": {"input": fifo, "output": f"tcp://127.0.0.1:{PPORT}", "job_idle_sec": 1.0},
       "screen_count_url": f"http://127.0.0.1:{CPORT}/count",
       "api": {"host": "127.0.0.1", "port": APIPORT, "token": "t0k"}}}
json.dump(cfg, open(os.path.join(work, "config_pi.json"), "w"))
pi = subprocess.Popen([sys.executable, "pi_print_gate.py"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
logs = []
threading.Thread(target=lambda: [logs.append(l.rstrip()) for l in pi.stdout], daemon=True).start()
time.sleep(1.5)
wfd = os.open(fifo, os.O_WRONLY)
api = f"http://127.0.0.1:{APIPORT}"
st = lambda: pcv._http_json(api + "/api/status", "t0k")
ok = True
def check(name, cond):
    global ok
    ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name)

def send(data, chunk=97):
    for i in range(0, len(data), chunk):          # ส่งทีละชิ้นเหมือน USB
        os.write(wfd, data[i:i + chunk]); time.sleep(0.002)

j5 = mk.pclxl(mk.label(5)); j30 = mk.pclxl(mk.label(30))
send(j5); time.sleep(1.0)
check("PCL XL 5 PCS vs screen 5 -> MATCH & forwarded byte-exact", st()["last"]["status"] == "MATCH" and printed[-1:] == [j5])
send(j30); time.sleep(1.0)
s = st(); check("30 vs 5 -> MISMATCH held, not printed", s["last"]["status"] == "MISMATCH" and s["held"] == 1 and len(printed) == 1)
try:
    pcv._http_json(api + "/api/release", "wrong", {}); check("bad token rejected", False)
except Exception:
    check("bad token rejected", True)

# remote card (โปรแกรมนับ) ผ่าน RemoteGate
rg = pcv.RemoteGate({"print_verify": {"remote_gate": {"url": api, "token": "t0k", "poll_sec": 0.3}}}, lambda: screen["v"]).start()
time.sleep(1.0)
snap = rg.snapshot()
check("RemoteGate sees MISMATCH + held 1", snap["last"].status == "MISMATCH" and snap["held"] == 1 and not snap["error"])
screen["v"] = 30
rg.recheck(); time.sleep(1.0)
check("screen -> 30, Re-check from PC -> MATCH forwarded", len(printed) == 2 and printed[-1] == j30 and st()["held"] == 0)

send(mk.pcl5(mk.label(7)) + j30)               # 2 งานติดกันในสายเดียว -> แยกด้วย PJL EOJ
time.sleep(1.2)
h = [r["status"] for r in st()["history"][-2:]]
check("2 back-to-back jobs split by PJL EOJ (PCL5 7 HOLD-mismatch, PCL XL 30 MATCH)", h == ["MISMATCH", "MATCH"] and len(printed) == 3)
rg.release(); time.sleep(1.0)
check("operator Release from PC -> printed + RELEASED", len(printed) == 4 and st()["last"]["status"] == "RELEASED")

send(b"\x1bE\x1b&l0OQTY: 30\x0c"); time.sleep(2.0)   # ไม่มี PJL -> จบงานด้วยความเงียบ
check("job without PJL ends by idle timeout -> MATCH", st()["last"]["status"] == "MATCH" and len(printed) == 5)

cs.stop(); time.sleep(0.3)                        # โปรแกรมนับปิด
send(j30); time.sleep(4.0)
s = st()
check("counter PC offline -> HOLD (not printed)", s["last"]["status"] == "HOLD" and len(printed) == 5)
print("   reason:", s["last"]["reason"][:90])
rg.discard(); time.sleep(0.8)
check("Discard -> held 0", st()["held"] == 0)
html = __import__("urllib.request").request.urlopen(api + "/").read().decode()
check("dashboard page served", "PI PRINT GATE" in html)
csvs = os.listdir(os.path.join(work, "logs"))
check("CSV log written", any(f.startswith("print_verify_") for f in csvs))
rg.stop(); os.close(wfd); pi.terminate(); pi.wait(5)
print("\n".join(l for l in logs if l.startswith(("Pi Print", "  ", "[PRINT]")))[:3000])
print("ALL", "PASS" if ok else "FAIL")
shutil.rmtree(work, ignore_errors=True)
sys.exit(0 if ok else 1)
