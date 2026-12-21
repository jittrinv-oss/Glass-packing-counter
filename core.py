# -*- coding: utf-8 -*-
"""
core.py  v2.1 - ส่วนประมวลผล (ไม่มี UI)

  3 ROI (zone):
    glass  : จุดวางกระจกบนกระดาษ   -> นับกระจก (PAPER -> GLASS -> PAPER = +1) + cycle time + batch
    paper  : กองกระดาษคราฟต์        -> นับการหยิบกระดาษ (IDLE -> BUSY -> IDLE = +1)
    pallet : จุดแพคลงพาเลท          -> นับการยกลงพาเลท (IDLE -> BUSY -> IDLE = +1)

  แต่ละ zone เลือกโหมดได้:
    rule : glass = สัดส่วนสีกระดาษ + motion,  paper/pallet = motion
    svm  : classifier เล็ก (color histogram และ/หรือ HOG + SVM) เทรนจากภาพที่ label เอง
"""
import csv
import glob
import json
import os
import statistics
import threading
import time
from collections import deque, OrderedDict, Counter
from datetime import datetime, timedelta

import cv2
import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "config.json")
LOG_DIR = os.path.join(BASE, "logs")
REPORT_DIR = os.path.join(BASE, "reports")
SNAP_DIR = os.path.join(BASE, "snapshots")
DATA_DIR = os.path.join(BASE, "dataset")
MODEL_DIR = os.path.join(BASE, "models")

RAW_HEADER = [
    "datetime",
    "date",
    "time",
    "hour",
    "shift",
    "line",
    "source",
    "batch_no",
    "event",
    "delta",
    "batch_count",
    "total",
    "cycle_sec",
    "cycle_status",
    "stop_sec",
    "paper_ratio",
    "dark_ratio",
    "zone",
]

ZONE_ORDER = ["glass", "paper", "pallet"]
ZONE_INFO = {
    "glass":  dict(title="Glass",  classes=["PAPER", "GLASS", "BUSY"], color="#2563EB",
                   event="AUTO", desc="จุดวางกระจก/คลุมกระดาษ"),
    "paper":  dict(title="Paper",  classes=["IDLE", "BUSY"], color="#C2410C",
                   event="PAPER", desc="กองกระดาษคราฟต์ (หยิบกระดาษ)"),
    "pallet": dict(title="Pallet", classes=["IDLE", "BUSY"], color="#7C3AED",
                   event="PALLET", desc="จุดแพคลงพาเลท"),
}

DEFAULT_ZONE_CFG = {
    "glass":  dict(roi=None, mode="rule", motion_thr=6.0),
    # paper / pallet: motion = % พื้นที่ที่เปลี่ยน (pixel diff > 12) -> threshold เป็น %
    "paper":  dict(
        roi=None,
        mode="rule",
        motion_thr=1.0,
        hold_sec=0.4,
        min_busy_sec=0.5,
        min_gap_sec=2.0,
    ),
    "pallet": dict(
        roi=None,
        mode="rule",
        motion_thr=1.0,
        hold_sec=0.5,
        min_busy_sec=0.8,
        min_gap_sec=5.0,
    ),
}

DEFAULT_CFG = {
    "source": "",
    "last_camera": "0",
    "last_video_dir": "",
    "warp_size": [400, 300],
    "inner_margin": 0.10,
    "paper_hsv_lo": [5, 50, 90],
    "paper_hsv_hi": [28, 200, 255],
    "paper_hi": 0.75,
    "paper_lo": 0.45,
    "dark_v": 70,
    "stable_sec": 0.6,
    "min_glass_sec": 0.8,
    "min_cycle_sec": 3.0,
    "batch_target": 5,
    "auto_new_batch": True,
    "batch_options": [3, 5],
    "line_name": "Packing-1",
    "target_cycle_sec": 20.0,
    "stop_threshold_sec": 60.0,
    "shift_A_start": "08:00",
    "shift_B_start": "20:00",
    "open_report_after": True,
    "svm_feature": "hist",          # hist | hog | hist+hog
    "svm_smooth": 5,                # majority vote กี่เฟรม
    "svm_normalize": False,         # ปรับแสง/สีก่อนสกัด feature (ทดสอบแล้วไม่ช่วยเสมอ)
    "zones": {},
}


# ---------------------------------------------------------------- helpers
def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    zones = cfg.get("zones") or {}
    for z in ZONE_ORDER:
        zc = dict(DEFAULT_ZONE_CFG[z])
        zc.update(zones.get(z, {}))
        zones[z] = zc
    # ย้าย ROI เดิม (v1.x / v2.0) -> zone glass
    if cfg.get("roi_norm") and not zones["glass"].get("roi"):
        zones["glass"]["roi"] = cfg["roi_norm"]
    if "motion_thr" in cfg and "motion_thr" not in (cfg.get("zones") or {}).get("glass", {}):
        zones["glass"]["motion_thr"] = cfg["motion_thr"]
    cfg.pop("roi_norm", None)
    cfg["zones"] = zones
    # print verify: เติมค่า default ที่ยังไม่มีใน config.json (ไม่ทับค่าที่ผู้ใช้ตั้งไว้)
    try:
        from print_count_verify import load_print_cfg
        cfg["print_verify"] = load_print_cfg(cfg)
    except Exception as e:
        print(f"[print_verify] config error: {e}")
    return cfg


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in cfg.items() if k != "_test_dir"}, f, indent=2, ensure_ascii=False)


def order_pts(pts):
    pts = np.array(pts, dtype=np.float32)
    s = pts.sum(1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                     pts[np.argmax(s)], pts[np.argmax(d)]], dtype=np.float32)


def shift_of(dt, cfg):
    a = datetime.strptime(cfg["shift_A_start"], "%H:%M").time()
    b = datetime.strptime(cfg["shift_B_start"], "%H:%M").time()
    t = dt.time()
    inA = (a <= t < b) if a < b else not (b <= t < a)
    return "A" if inA else "B"


def output_dir(cfg, folder):
    if cfg and cfg.get("_test_dir"):
        return os.path.join(cfg["_test_dir"], folder)
    return LOG_DIR if folder == "logs" else REPORT_DIR


def raw_path(date_str, cfg=None):
    return os.path.join(output_dir(cfg, "logs"), f"raw_{date_str}.csv")


def fmt_sec(s):
    s = int(round(s))
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def parse_days(s):
    s = s.replace("/", "").replace(" ", "")
    if "-" in s:
        a, b = s.split("-", 1)
        d0, d1 = datetime.strptime(a, "%Y%m%d"), datetime.strptime(b, "%Y%m%d")
        out = []
        while d0 <= d1:
            out.append(d0.strftime("%Y%m%d"))
            d0 += timedelta(days=1)
        return out
    datetime.strptime(s, "%Y%m%d")
    return [s]


def available_days(cfg=None):
    directory = output_dir(cfg, "logs")
    if not os.path.isdir(directory):
        return []
    return sorted(f[4:12] for f in os.listdir(directory) if f.startswith("raw_") and f.endswith(".csv"))


def read_raw(path):
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:                      # log เก่าไม่มีคอลัมน์ zone = glass
        if not r.get("zone"):
            r["zone"] = "glass"
    return rows


def migrate_raw(path):
    """log เก่า (ไม่มีคอลัมน์ zone) -> เขียนใหม่ตาม header v2.1"""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        head = f.readline().strip().split(",")
    if "zone" in head:
        return
    rows = read_raw(path)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=RAW_HEADER, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in RAW_HEADER})


# ---------------------------------------------------------------- grabber
class FrameGrabber:
    def __init__(self, src):
        self.src = int(src) if str(src).isdigit() else src
        self.is_file = isinstance(self.src, str) and os.path.isfile(self.src)
        self.frame, self.ok, self.stopped, self.ended = None, False, False, False
        self.paused = False
        self.fid = 0
        self.lock = threading.Lock()
        self.cap = self._open()
        self.opened = self.cap.isOpened()
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 25
        if self.fps <= 1 or self.fps > 120:
            self.fps = 25
        self.nframes = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if self.is_file else 0
        self.pos = 0
        self._restart = False
        threading.Thread(target=self._run, daemon=True).start()

    def _open(self):
        if isinstance(self.src, str) and self.src.lower().startswith("rtsp"):
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
            cap = cv2.VideoCapture(self.src, cv2.CAP_FFMPEG)
        elif isinstance(self.src, int) and os.name == "nt":
            cap = cv2.VideoCapture(self.src, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(self.src)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self):
        while not self.stopped:
            if self.is_file and self._restart:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                self.pos, self.ended, self._restart = 0, False, False
            if self.is_file and (self.paused or self.ended):
                time.sleep(0.05)
                continue
            t0 = time.time()
            ok, f = self.cap.read()
            if not ok:
                self.ok = False
                if self.is_file:
                    self.ended = True
                    continue
                time.sleep(1.0)
                self.cap.release()
                self.cap = self._open()
                continue
            with self.lock:
                self.frame, self.ok = f, True
                self.fid += 1
                self.pos += 1
            if self.is_file:
                time.sleep(max(0, 1.0 / self.fps - (time.time() - t0)))

    def replay(self):
        if self.is_file:
            self._restart = True
            self.paused = False

    def read(self):
        with self.lock:
            return self.ok, self.fid, None if self.frame is None else self.frame.copy()

    def release(self):
        self.stopped = True
        time.sleep(0.1)
        self.cap.release()


# ================================================================ classifier
_HOG = cv2.HOGDescriptor((64, 64), (32, 32), (16, 16), (16, 16), 9)   # 324 dims


def normalize_light(s):
    """ลดผลของแสง: blur ลด noise + gray-world (ตัดสีอมเหลือง/ฟ้า) + ปรับความสว่างเฉลี่ย = 128"""
    s = cv2.GaussianBlur(s, (5, 5), 0)
    f = s.astype(np.float32)
    ch = f.reshape(-1, 3).mean(0) + 1e-3
    f *= (ch.mean() / ch)[None, None, :]
    f *= 128.0 / (f.mean() + 1e-3)
    return np.clip(f, 0, 255).astype(np.uint8)


def extract_features(img, kind="hist+hog", norm=True):
    """img = BGR crop ของ ROI -> feature vector (float32)"""
    s = cv2.resize(img, (64, 64), interpolation=cv2.INTER_AREA)
    if norm:
        s = normalize_light(s)
    feats = []
    if "hist" in kind:
        hsv = cv2.cvtColor(s, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
        h = np.sqrt(h / (h.sum() + 1e-6))                     # Hellinger
        feats.append(h)
        # สัดส่วนสีพื้นฐานใน 3x3 ช่อง (ตำแหน่งสี)
        g = cv2.resize(hsv, (3, 3), interpolation=cv2.INTER_AREA).reshape(-1, 3).astype(np.float32)
        feats.append((g / np.array([180, 255, 255], np.float32)).ravel())
    if "hog" in kind:
        gray = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY)
        feats.append(_HOG.compute(gray).ravel())
    return np.concatenate(feats).astype(np.float32)


def dataset_counts(zone):
    out = OrderedDict()
    for c in ZONE_INFO[zone]["classes"]:
        out[c] = len(glob.glob(os.path.join(DATA_DIR, zone, c, "*.png")))
    return out


def save_sample(zone, cls, crop):
    d = os.path.join(DATA_DIR, zone, cls)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{datetime.now():%Y%m%d_%H%M%S_%f}.png")
    cv2.imwrite(p, cv2.resize(crop, (160, 120), interpolation=cv2.INTER_AREA))
    return p


def load_dataset(zone, kind, norm=True):
    X, y = [], []
    classes = ZONE_INFO[zone]["classes"]
    for i, c in enumerate(classes):
        for p in sorted(glob.glob(os.path.join(DATA_DIR, zone, c, "*.png"))):
            im = cv2.imread(p)
            if im is not None:
                X.append(extract_features(im, kind, norm))
                y.append(i)
    return (np.array(X, np.float32) if X else np.zeros((0, 1), np.float32)), np.array(y, np.int32), classes


def _svm_fit(Xtr, ytr, C=None, gamma=None):
    svm = cv2.ml.SVM_create()
    svm.setType(cv2.ml.SVM_C_SVC)
    svm.setKernel(cv2.ml.SVM_RBF)
    svm.setTermCriteria((cv2.TERM_CRITERIA_MAX_ITER + cv2.TERM_CRITERIA_EPS, 2000, 1e-4))
    if C is None:
        k = int(max(2, min(5, np.bincount(ytr)[np.bincount(ytr) > 0].min())))
        d = Xtr.shape[1]
        cg = cv2.ml.ParamGrid_create(0.1, 1000.0, 10.0)               # C: 0.1 .. 100
        gg = cv2.ml.ParamGrid_create(0.03 / d, 30.0 / d, 3.1623)      # gamma รอบ 1/d
        z = cv2.ml.ParamGrid_create(0, 0, 0)
        svm.trainAuto(Xtr, cv2.ml.ROW_SAMPLE, ytr, k, cg, gg, z, z, z, z, True)
    else:
        svm.setC(C)
        svm.setGamma(gamma)
        svm.train(Xtr, cv2.ml.ROW_SAMPLE, ytr)
    return svm


def train_zone(zone, kind="hist+hog", val_ratio=0.25, seed=0, norm=True):
    """เทรน SVM ของ zone -> dict ผลลัพธ์ (accuracy บนชุด validation ที่แยกไว้)"""
    X, y, classes = load_dataset(zone, kind, norm)
    counts = {c: int((y == i).sum()) for i, c in enumerate(classes)}
    used = [i for i, c in enumerate(classes) if counts[c] > 0]
    if len(used) < 2 or min(counts[classes[i]] for i in used) < 5:
        return dict(
            ok=False,
            msg="ต้องมีอย่างน้อย 2 class และ class ละ >= 5 ภาพ (แนะนำ 50-150)",
            counts=counts,
        )
    rng = np.random.default_rng(seed)
    tr, va = [], []
    for i in used:                                   # แบ่งแบบ stratified
        idx = np.where(y == i)[0]
        rng.shuffle(idx)
        n_va = max(1, int(round(len(idx) * val_ratio)))
        va += list(idx[:n_va])
        tr += list(idx[n_va:])
    tr, va = np.array(tr), np.array(va)
    mu = X[tr].mean(0)
    sd = X[tr].std(0) + 1e-6
    t0 = time.time()
    svm = _svm_fit((X[tr] - mu) / sd, y[tr])
    C, gamma = svm.getC(), svm.getGamma()
    pred = svm.predict((X[va] - mu) / sd)[1].ravel().astype(int)
    acc = float((pred == y[va]).mean())
    cm = np.zeros((len(classes), len(classes)), int)
    for t, p in zip(y[va], pred):
        cm[t, p] += 1
    # เทรนตัวจริงด้วยข้อมูลทั้งหมด
    mu = X.mean(0)
    sd = X.std(0) + 1e-6
    svm = _svm_fit((X - mu) / sd, y, C, gamma)
    os.makedirs(MODEL_DIR, exist_ok=True)
    svm.save(os.path.join(MODEL_DIR, f"{zone}.yml"))
    np.savez(os.path.join(MODEL_DIR, f"{zone}_norm.npz"), mu=mu, sd=sd)
    meta = dict(
        zone=zone,
        classes=classes,
        kind=kind,
        norm=bool(norm),
        counts=counts,
        val_acc=acc,
        confusion=cm.tolist(),
        C=C,
        gamma=gamma,
        n_train=int(len(tr)),
        n_val=int(len(va)),
        trained=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        sec=round(time.time() - t0, 2),
    )
    with open(os.path.join(MODEL_DIR, f"{zone}.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    meta["ok"] = True
    return meta


class ZoneClassifier:
    def __init__(self, zone, smooth=5):
        self.zone = zone
        self.ok = False
        self.hist = deque(maxlen=max(1, smooth))
        self.load()

    def load(self):
        self.ok = False
        p = os.path.join(MODEL_DIR, f"{self.zone}.yml")
        if not os.path.exists(p):
            return False
        try:
            self.svm = cv2.ml.SVM_load(p)
            n = np.load(os.path.join(MODEL_DIR, f"{self.zone}_norm.npz"))
            self.mu, self.sd = n["mu"], n["sd"]
            with open(os.path.join(MODEL_DIR, f"{self.zone}.json"), encoding="utf-8") as f:
                self.meta = json.load(f)
            self.classes, self.kind = self.meta["classes"], self.meta["kind"]
            self.norm = self.meta.get("norm", False)
            self.ok = True
        except Exception as e:
            print("model load error:", e)
        self.hist.clear()
        return self.ok

    def predict(self, crop):
        if not self.ok:
            return None
        f = (extract_features(crop, self.kind, self.norm) - self.mu) / self.sd
        i = int(self.svm.predict(f[None, :].astype(np.float32))[1][0, 0])
        self.hist.append(i)
        return self.classes[Counter(self.hist).most_common(1)[0][0]]


# ================================================================ analysis
class ZoneAnalyzer:
    def __init__(self, cfg, zone):
        self.cfg, self.zone = cfg, zone
        self.prev_small = None
        self.M, self.M_shape, self.M_roi = None, None, None
        self.clf = ZoneClassifier(zone, cfg.get("svm_smooth", 5))

    @property
    def zcfg(self):
        return self.cfg["zones"][self.zone]

    def reset(self):
        self.M, self.prev_small = None, None
        self.clf.hist.clear()

    def _matrix(self, shape):
        roi = self.zcfg.get("roi")
        if not roi:
            return None
        if self.M is None or self.M_shape != shape[:2] or self.M_roi != roi:
            h, w = shape[:2]
            ww, hh = self.cfg["warp_size"]
            src = order_pts([[x * w, y * h] for x, y in roi])
            dst = np.array([[0, 0], [ww, 0], [ww, hh], [0, hh]], np.float32)
            self.M, self.M_shape, self.M_roi = cv2.getPerspectiveTransform(src, dst), shape[:2], roi
        return self.M

    def crop(self, frame):
        w, h = self.cfg["warp_size"]
        M = self._matrix(frame.shape)
        if M is None:
            return None
        warped = cv2.warpPerspective(frame, M, (w, h))
        m = self.cfg["inner_margin"] if self.zone == "glass" else 0.03
        x0, y0 = int(w * m), int(h * m)
        return warped[y0:h - y0, x0:w - x0]

    def measure(self, frame):
        roi = self.crop(frame)
        if roi is None:
            return None
        small = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), (80, 60)), (3, 3), 0)
        if self.prev_small is None:
            motion = 0.0
        elif self.zone == "glass":                      # เฉลี่ยความต่าง (เหมือน v1.x)
            motion = float(np.mean(cv2.absdiff(small, self.prev_small)))
        else:                                           # % พื้นที่ที่เปลี่ยน
            motion = 100.0 * float(np.mean(cv2.absdiff(small, self.prev_small) > 12))
        self.prev_small = small
        out = dict(roi=roi, motion=motion, moving=motion >= self.zcfg["motion_thr"])
        if self.zone == "glass":
            hsv = cv2.cvtColor(cv2.GaussianBlur(roi, (5, 5), 0), cv2.COLOR_BGR2HSV)
            paper = cv2.inRange(hsv, np.array(self.zcfg.get("paper_hsv_lo", self.cfg["paper_hsv_lo"]), np.uint8),
                                np.array(self.zcfg.get("paper_hsv_hi", self.cfg["paper_hsv_hi"]), np.uint8))
            paper = cv2.morphologyEx(paper, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            pr = float(np.count_nonzero(paper)) / paper.size
            if self.zcfg.get("count_base_paper") or not self.cfg["zones"]["pallet"].get("roi"):
                table = (hsv[:, :, 0] < 24) & (hsv[:, :, 1] < 40) & (hsv[:, :, 2] >= 60) & (hsv[:, :, 2] <= 235)
                out["table_visible"] = float(np.mean(table)) >= 0.70
            out.update(mask=paper, paper=pr,
                       dark=float(np.count_nonzero(hsv[:, :, 2] < self.cfg["dark_v"])) / paper.size)
            rule = "PAPER" if pr >= self.cfg["paper_hi"] else ("GLASS" if pr <= self.cfg["paper_lo"] else None)
        else:
            rule = "BUSY" if out["moving"] else "IDLE"
        if self.zone == "pallet" and self.zcfg.get("profile") == "wrapped_rack":
            out.update(self.wrapped_pack(roi))
        elif self.zone == "pallet":
            gray = cv2.resize(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), (96, 96))
            gradient = np.abs(np.diff(gray.astype(np.float32), axis=0))
            strips = np.array_split(gradient[3:-3], 8, axis=1)
            profiles = np.array([strip.mean(axis=1) for strip in strips])
            rows = profiles.argmax(axis=1)
            edge = int(np.median(rows))
            agreement = (np.abs(rows - edge) <= 2) & (profiles.max(axis=1) >= 12)
            out["edge"] = edge if agreement.sum() >= 7 else None
        out["rule"] = rule
        svm = self.clf.predict(roi) if (self.zcfg.get("mode") == "svm" and self.clf.ok) else None
        out["svm"] = svm
        out["mode"] = "svm" if svm is not None else "rule"
        out["state"] = svm if svm is not None else (rule or "UNSURE")
        if (self.zone == "glass" and out["state"] == "GLASS"
                and self.zcfg.get("pane_min_fraction") and not self.visible_glass(frame)):
            out["state"] = "UNSURE"
        return out

    def visible_glass(self, frame):
        # Include the pane around the small cover-detection ROI. A fold or
        # an exposed grey tabletop alone must not arm the next count.
        points = np.asarray(self.zcfg["roi"])
        low, high = points.min(axis=0), points.max(axis=0)
        margin = (high - low) * [1.15, 0.75]
        h, w = frame.shape[:2]
        x0, y0 = (np.maximum(0, low - margin) * [w, h]).astype(int)
        x1, y1 = (np.minimum(1, high + margin) * [w, h]).astype(int)
        area = frame[y0:y1, x0:x1]
        if not area.size:
            return False
        sample = cv2.resize(area, (192, 72), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(sample, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, tuple(self.zcfg["pane_hsv_lo"]), tuple(self.zcfg["pane_hsv_hi"]))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return any(cv2.contourArea(c) >= mask.size * self.zcfg["pane_min_fraction"]
                   for c in contours)

    def wrapped_pack(self, roi):
        # Rectify a strip across the face and foot of the paper-wrapped load.
        hsv = cv2.cvtColor(cv2.resize(roi, (80, 240)), cv2.COLOR_BGR2HSV)
        wrap = cv2.inRange(hsv, (4, 53, 43), (34, 255, 255)) > 0
        present = wrap.sum(axis=0) > 55
        if present.mean() < 0.05:
            edge = 0.0
        elif present.mean() >= 0.90:
            bottoms = 239 - wrap[::-1, present].argmax(axis=0)
            edge = float(np.mean(bottoms)) if np.std(bottoms) < 5 else None
        else:
            edge = None
        # These strips lie above and below the packs. An obstructed view
        # must clear before a changed pack outline can become a placement.
        guard = hsv[[8, 16, 224, 232], :, 2].astype(np.int16)
        return dict(pack_edge=edge, guard=guard)

    def learn_paper_color(self, frame):
        c = self.crop(frame)
        if c is None:
            return
        hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV).reshape(-1, 3)
        p5, p95 = np.percentile(hsv, 3, axis=0), np.percentile(hsv, 97, axis=0)
        self.cfg["paper_hsv_lo"] = [max(0, int(p5[0]) - 3), max(0, int(p5[1]) - 25), max(0, int(p5[2]) - 40)]
        self.cfg["paper_hsv_hi"] = [min(179, int(p95[0]) + 3), min(255, int(p95[1]) + 25), 255]


# ================================================================ counters
def _log_row(cfg, **kw):
    dt = datetime.now()
    p = raw_path(dt.strftime("%Y%m%d"), cfg)
    migrate_raw(p)
    new = not os.path.exists(p)
    row = {k: "" for k in RAW_HEADER}
    row.update(datetime=dt.strftime("%Y-%m-%d %H:%M:%S"), date=dt.strftime("%Y-%m-%d"),
               time=dt.strftime("%H:%M:%S"), hour=dt.hour, shift=shift_of(dt, cfg),
               line=cfg["line_name"], source=os.path.basename(str(cfg.get("source", ""))))
    row.update({k: v for k, v in kw.items() if v is not None})
    with open(p, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=RAW_HEADER)
        if new:
            w.writeheader()
        w.writerow(row)


class ZoneCounter:
    """paper / pallet : IDLE -> BUSY -> IDLE = +1"""

    def __init__(self, cfg, zone, ev):
        self.cfg, self.zone, self.ev = cfg, zone, ev
        self.total = 0
        self.state = "IDLE"
        self.cand, self.cand_t = None, 0.0
        self.busy_since = None
        self.last_t = 0.0
        self.last_interval = None
        self.intervals = []
        self.flash_t = 0.0
        self.reset_state()

    @property
    def zc(self):
        return self.cfg["zones"][self.zone]

    def reset_state(self):
        self.state, self.cand, self.busy_since = "IDLE", None, None
        self.pending_until = None
        self.base_edge = self.candidate_edge = self.edge_since = None
        self.disturbed = False
        self.guard_ref = None
        self.samples = deque(maxlen=120)

    def update(self, m, now):
        raw = "BUSY" if m["state"] == "BUSY" else "IDLE"
        if self.zone == "pallet":
            if "pack_edge" in m:
                return self.update_wrapped(m, now)
            return self.update_stack(m, raw, now)
        # A pickup can still be in motion when the sheet is covered.
        # Arm once during the gesture; releasing the hand must not rearm it.
        if self.pending_until is not None and now > self.pending_until:
            self.pending_until = None
        if raw == "BUSY":
            self.cand_t = now
            if self.busy_since is None:
                self.busy_since = now
            if self.state == "IDLE" and now - self.busy_since >= self.zc.get("pickup_sec", 0.20):
                self.state = "BUSY"
                self.pending_until = now + self.zc.get("confirm_window_sec", 15.0)
        elif self.busy_since is not None:
            if now - self.cand_t >= self.zc["hold_sec"]:
                self.state, self.busy_since = "IDLE", None
            elif self.state == "IDLE":
                # Sub-threshold isolated movement is insufficient evidence.
                self.busy_since = None
        return False

    def confirm_cover(self, now):
        expires = self.pending_until
        self.pending_until = None
        if expires is not None and now <= expires:
            self.add(1, now)

    def update_wrapped(self, m, now):
        edge, guard = m["pack_edge"], m["guard"]
        blocked = (self.guard_ref is not None and
                   np.mean(np.abs(guard - self.guard_ref) > 22) > 0.20)
        if m["moving"] or blocked or edge is None:
            self.disturbed = True
            self.samples.clear()
            return False
        self.samples.append((now, edge))
        hold = self.zc.get("edge_hold_sec", 1.0)
        while len(self.samples) > 1 and self.samples[1][0] <= now - hold:
            self.samples.popleft()
        if now - self.samples[0][0] < hold:
            return False
        values = [v for _, v in self.samples]
        if max(values) - min(values) > 1.5:
            return False
        level = float(np.median(values))
        if self.base_edge is None or level == 0:
            self.guard_ref, self.base_edge = guard.copy(), level
            self.disturbed = False
            return False
        if not self.disturbed:
            return False
        self.disturbed = False
        if level - self.base_edge >= self.zc.get("min_advance_px", 1.5):
            self.base_edge = level
            if not self.last_t or now - self.last_t >= self.zc["min_gap_sec"]:
                self.add(1, now)
                return True
        return False

    def update_stack(self, m, raw, now):
        edge = m.get("edge")
        if raw == "BUSY" or m.get("moving") or edge is None:
            self.disturbed = True
            self.edge_since = None
            return False
        if self.edge_since is None or abs(edge - self.candidate_edge) > 1:
            self.candidate_edge, self.edge_since = edge, now
            return False
        if now - self.edge_since < self.zc.get("edge_hold_sec", 1.0):
            return False
        if self.base_edge is None:
            self.base_edge, self.disturbed = edge, False
            return False
        rise = self.base_edge - edge
        if abs(rise) <= 1:
            self.disturbed = False
        elif self.disturbed and self.zc.get("min_rise_px", 3) <= rise <= self.zc.get("max_rise_px", 12):
            if not self.last_t or now - self.last_t >= self.zc["min_gap_sec"]:
                self.add(1, now)
                self.base_edge, self.disturbed = edge, False
                return True
        return False

    def add(self, n, now, mode="AUTO"):
        iv = (now - self.last_t) if (self.last_t and mode == "AUTO") else None
        if mode == "AUTO":
            self.last_t = now
            if iv:
                self.intervals.append(iv)
            self.last_interval = iv
        n = max(n, -self.total)
        if not n:
            return
        self.total += n
        self.flash_t = now
        name = ZONE_INFO[self.zone]["title"]
        self.ev(f"{name} {n:+d} -> {self.total}" + (f"  ({iv:.1f}s)" if iv else ""), self.zone)
        _log_row(self.cfg, event=ZONE_INFO[self.zone]["event"] if mode == "AUTO" else f"{ZONE_INFO[self.zone]['event']}_MANUAL",
                 delta=n, total=self.total, cycle_sec=f"{iv:.1f}" if iv else "", zone=self.zone)


class PackCounter:
    """zone glass : PAPER -> GLASS -> PAPER = +1  (+ batch + cycle time)"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.base_paper = 0
        self.base_candidate = self.base_since = None
        self.base_armed = False
        self.removal_armed = False
        self.empty_since = None
        self.pending_cover = None
        self.returned_cover = False
        self.covered = self.total = self.batch = 0
        self.batch_no = 1
        self.last_batch_count = 0      # จำนวนของ batch ที่เพิ่งปิด (ใช้ตรวจฉลากหลัง auto new batch)
        self.state = "INIT"
        self.candidate = self.stable_since = self.glass_since = None
        self.last_count_t = 0.0
        self.count_times = deque(maxlen=60)
        self.events = deque(maxlen=50)
        self.day = datetime.now().strftime("%Y%m%d")
        self.cycles = []
        self.last_cycle = None
        self.last_status = ""
        self.stop_count = 0
        self.stop_sec = 0.0
        self.flash_t = 0.0
        self.zones = {z: ZoneCounter(cfg, z, self.ev) for z in ("paper", "pallet")}
        os.makedirs(output_dir(cfg, "logs"), exist_ok=True)
        self.restore_today()

    def restore_today(self):
        p = raw_path(self.day, self.cfg)
        if not os.path.exists(p):
            return
        try:
            rows = read_raw(p)
        except Exception:
            return
        g = [r for r in rows if r["zone"] == "glass"]
        if g:
            last = g[-1]
            self.total = int(last["total"] or 0)
            self.batch = int(last["batch_count"] or 0)
            self.batch_no = int(last["batch_no"] or 1)
            if last["event"] == "BATCH_END":
                self.last_batch_count = self.batch
                self.batch_no += 1
                self.batch = 0
        self.base_paper = sum(int(r["delta"] or 0) for r in rows if r["event"] == "BASE_PAPER")
        self.covered = sum(r["event"] in ("AUTO", "COVER") for r in g)
        for r in g:
            if r["event"] in ("AUTO", "AUTO_PLACED") and r["cycle_sec"]:
                if r["cycle_status"] == "NORMAL":
                    self.cycles.append(float(r["cycle_sec"]))
                elif r["cycle_status"] == "STOP":
                    self.stop_count += 1
                    self.stop_sec += float(r["stop_sec"] or 0)
        for z, zc in self.zones.items():
            zr = [r for r in rows if r["zone"] == z]
            if zr:
                zc.total = int(zr[-1]["total"] or 0)
                zc.intervals = [float(r["cycle_sec"]) for r in zr if r["cycle_sec"]]
        self.ev(f"Restored today: glass {self.total}, paper {self.zones['paper'].total}, "
                f"pallet {self.zones['pallet'].total}")

    def ev(self, txt, kind="info"):
        self.events.appendleft((datetime.now().strftime("%H:%M:%S"), txt, kind))

    def reset_state(self):
        self.pending_cover = None
        self.returned_cover = False
        self.base_candidate = self.base_since = None
        self.base_armed = False
        self.removal_armed = False
        self.empty_since = None
        self.state, self.candidate, self.stable_since, self.glass_since = "INIT", None, None, None
        for z in self.zones.values():
            z.reset_state()

    def reset_cycle_ref(self):
        self.last_count_t = 0.0
        for z in self.zones.values():
            z.last_t = 0.0

    def rollover(self):
        today = datetime.now().strftime("%Y%m%d")
        if today == self.day:
            return None
        old, self.day = self.day, today
        self.pending_cover = None
        self.base_paper = 0
        self.covered = self.total = 0
        self.cycles, self.stop_count, self.stop_sec = [], 0, 0.0
        self.last_cycle, self.last_status = None, ""
        for z in self.zones.values():
            z.total, z.intervals = 0, []
        self.ev("New day -> totals reset")
        return old

    @property
    def paper_used(self):
        return self.covered + self.base_paper

    def update_base_paper(self, m, now):
        if not self.cfg["zones"]["glass"].get("count_base_paper"):
            return
        observed = None
        if not m["moving"]:
            if m.get("table_visible"):
                observed = "TABLE"
            elif m["state"] == "PAPER":
                observed = "PAPER"
        if observed != self.base_candidate:
            self.base_candidate, self.base_since = observed, now
        if observed is None or now - self.base_since < self.cfg["stable_sec"]:
            return
        if observed == "TABLE":
            self.base_armed = True
            self.glass_since = None
        elif self.base_armed:
            self.base_armed = False
            self.base_paper += 1
            _log_row(self.cfg, event="BASE_PAPER", delta=1,
                     total=self.base_paper, zone="paper_base")
            self.ev("Base paper placed", "paper")

    def update_removal(self, m, now):
        if self.cfg["zones"]["pallet"].get("roi"):
            return
        if m.get("table_visible") and not m["moving"]:
            if self.empty_since is None:
                self.empty_since = now
            if self.removal_armed and now - self.empty_since >= self.cfg["stable_sec"]:
                self.zones["pallet"].add(1, now)
                self.removal_armed = False
                self.ev("Pack removed from table", "pallet")
        else:
            self.empty_since = None

    def commit_cover(self, m, now):
        self.covered += 1
        self.zones["paper"].confirm_cover(now)
        if self.cfg["zones"]["glass"].get("count_on_placement"):
            _log_row(self.cfg, event="COVER", delta=0, total=self.total,
                     batch_no=self.batch_no, batch_count=self.batch, zone="glass")
            return None
        return self._add(1, now, "AUTO", m)

    def update(self, m, now):
        """m = ผลจาก ZoneAnalyzer(glass).measure"""
        self.update_removal(m, now)
        self.update_base_paper(m, now)
        busy = m["moving"] or m["state"] == "BUSY"
        obs = m["state"] if not busy and m["state"] in ("PAPER", "GLASS") else None
        if obs != self.candidate:
            self.candidate, self.stable_since = obs, now
        committed = None
        if self.pending_cover is not None:
            evidence, detected_at = self.pending_cover
            if obs == "GLASS" and now - self.stable_since >= self.cfg["stable_sec"]:
                self.pending_cover = None
                self.returned_cover = True
                self.ev("Cover cancelled: same glass exposed again", "warn")
            elif (obs != "GLASS" and
                  now - detected_at >= self.cfg["zones"]["glass"].get("cover_return_sec", 0)):
                self.pending_cover = None
                committed = self.commit_cover(evidence, detected_at)
        if obs is None or obs == self.state or now - self.stable_since < self.cfg["stable_sec"]:
            return committed
        prev, self.state = self.state, obs
        if obs == "GLASS":
            same_glass = self.returned_cover
            self.returned_cover = False
            self.removal_armed = True
            self.glass_since = now
            if prev != "INIT":
                self.ev("Glass placed")
            if self.cfg["zones"]["glass"].get("count_on_placement") and not same_glass:
                if not self.last_count_t or now - self.last_count_t >= self.cfg["min_cycle_sec"]:
                    return self._add(1, now, "AUTO", m)
            return None
        if prev == "INIT" and obs == "PAPER":
            self.removal_armed = True
        if self.glass_since is None:
            return None
        dur = now - self.glass_since
        self.glass_since = None
        if dur < self.cfg["min_glass_sec"]:
            self.ev(f"Ignore (glass {dur:.1f}s)", "warn")
            return None
        if (not self.cfg["zones"]["glass"].get("count_on_placement")
                and self.last_count_t and now - self.last_count_t < self.cfg["min_cycle_sec"]):
            self.ev("Ignore (too fast)", "warn")
            return None
        if self.cfg["zones"]["glass"].get("cover_return_sec", 0) > 0:
            self.pending_cover = (dict(m), now)
            self.ev("Cover pending confirmation", "info")
            return committed
        return self.commit_cover(m, now)

    def avg_cycle(self):
        return statistics.mean(self.cycles) if self.cycles else None

    def _add(self, n, now, mode, m=None):
        cycle, status, stop = None, "", 0.0
        if mode == "AUTO":
            if self.last_count_t:
                cycle = now - self.last_count_t
                if cycle <= self.cfg["stop_threshold_sec"]:
                    status = "NORMAL"
                    self.cycles.append(cycle)
                else:
                    status = "STOP"
                    ref = self.avg_cycle() or self.cfg["target_cycle_sec"]
                    stop = max(0.0, cycle - ref)
                    self.stop_count += 1
                    self.stop_sec += stop
            else:
                status = "FIRST"
            self.last_cycle, self.last_status = cycle, status
            self.last_count_t = now
            self.count_times.append(now)
        n = max(n, -self.total, -self.batch)
        if n == 0:
            return None
        self.total = max(0, self.total + n)
        self.batch = max(0, self.batch + n)
        self.flash_t = now
        extra = f"  ({cycle:.1f}s {status})" if cycle else ""
        kind = "stop" if status == "STOP" else ("count" if mode == "AUTO" else "manual")
        self.ev(f"Glass {mode} {n:+d} -> batch {self.batch}{extra}", kind)
        _log_row(self.cfg, batch_no=self.batch_no, event=("AUTO_PLACED" if mode == "AUTO" and self.cfg["zones"]["glass"].get("count_on_placement") else mode), delta=n, batch_count=self.batch,
                 total=self.total, cycle_sec=f"{cycle:.1f}" if cycle else "", cycle_status=status,
                 stop_sec=f"{stop:.1f}" if stop else "",
                 paper_ratio=f"{m['paper']:.3f}" if m and "paper" in m else "",
                 dark_ratio=f"{m['dark']:.3f}" if m and "dark" in m else "", zone="glass")
        if n > 0:
            self.finish_full_batch()
        return mode

    def manual(self, n, now):
        return self._add(n, now, "MANUAL")

    def finish_full_batch(self):
        target = int(self.cfg.get("batch_target") or 0)
        if self.cfg.get("auto_new_batch", True) and target > 0 and self.batch >= target:
            self.new_batch()

    def new_batch(self):
        _log_row(self.cfg, batch_no=self.batch_no, event="BATCH_END", delta=0,
                 batch_count=self.batch, total=self.total, zone="glass")
        self.last_batch_count = self.batch
        self.batch_no += 1
        self.batch = 0
        self.ev(f"New batch #{self.batch_no}")

    def speed(self, now):
        return float(len([x for x in self.count_times if now - x <= 60]))


# ================================================================ daily report
def _stats(vals):
    if not vals:
        return ["", "", "", ""]
    return [f"{statistics.mean(vals):.1f}", f"{min(vals):.1f}", f"{max(vals):.1f}",
            f"{statistics.median(vals):.1f}"]


def make_daily_report(date_str, cfg):
    p = raw_path(date_str, cfg)
    if not os.path.exists(p):
        return None
    allrows = read_raw(p)
    rows = [r for r in allrows if r["zone"] == "glass"]
    cnt_rows = [r for r in rows if r["event"] in ("AUTO", "AUTO_PLACED", "MANUAL")]
    auto = [r for r in rows if r["event"] in ("AUTO", "AUTO_PLACED")]
    covered_count = sum(r["event"] in ("AUTO", "COVER") for r in rows)
    manual = sum(int(r["delta"]) for r in rows if r["event"] == "MANUAL")
    net = sum(int(r["delta"]) for r in cnt_rows)
    normal = [float(r["cycle_sec"]) for r in auto if r["cycle_status"] == "NORMAL" and r["cycle_sec"]]
    stops = [r for r in auto if r["cycle_status"] == "STOP"]
    stop_total = sum(float(r["stop_sec"] or 0) for r in stops)
    tgt = float(cfg["target_cycle_sec"])
    first_t = auto[0]["time"] if auto else ""
    last_t = auto[-1]["time"] if auto else ""
    span = 0.0
    if len(auto) > 1:
        span = (datetime.strptime(auto[-1]["datetime"], "%Y-%m-%d %H:%M:%S") -
                datetime.strptime(auto[0]["datetime"], "%Y-%m-%d %H:%M:%S")).total_seconds()
    run_sec = sum(normal) + sum(float(r["cycle_sec"]) - float(r["stop_sec"] or 0) for r in stops)
    avg = statistics.mean(normal) if normal else 0
    eff = (tgt / avg * 100) if avg else 0
    avail = (1 - stop_total / span) * 100 if span else 0

    zone_rows = {z: [r for r in allrows if r["zone"] == z] for z in ("paper", "pallet")}
    zone_net = {z: sum(int(r["delta"] or 0) for r in rs) for z, rs in zone_rows.items()}

    os.makedirs(output_dir(cfg, "reports"), exist_ok=True)
    out = os.path.join(output_dir(cfg, "reports"), f"report_{date_str}.csv")
    d_fmt = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["GLASS PACKING DAILY REPORT"])
        w.writerow(["Line", cfg["line_name"]])
        w.writerow(["Date", d_fmt])
        w.writerow(["Generated", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
        w.writerow([])
        w.writerow(["[SUMMARY]", "Value", "Unit"])
        for k, v, u in [
            ("Total packed (net)", net, "sheets"),
            ("Sheets covered (automatic)", covered_count, "sheets"),
            ("Manual adjust", f"{manual:+d}", "sheets"),
            ("Paper used (base sheets + confirmed covers)",
             covered_count + sum(int(r["delta"] or 0) for r in allrows if r["event"] == "BASE_PAPER"), "sheets"),
            ("Pickup confirmations (paper ROI)", zone_net["paper"], "times"),
            ("Pallet loads (pallet ROI)", zone_net["pallet"], "times"),
            ("First count", first_t, ""),
            ("Last count", last_t, ""),
            ("Working span (first-last)", fmt_sec(span), "h:mm:ss"),
            ("Target cycle", f"{tgt:.1f}", "sec"),
            ("Avg cycle (normal)", f"{avg:.1f}" if avg else "", "sec"),
            ("Min cycle", f"{min(normal):.1f}" if normal else "", "sec"),
            ("Max cycle (normal)", f"{max(normal):.1f}" if normal else "", "sec"),
            ("Median cycle", f"{statistics.median(normal):.1f}" if normal else "", "sec"),
            ("Stop threshold", f"{cfg['stop_threshold_sec']:.0f}", "sec"),
            ("Stop count", len(stops), "times"),
            ("Total stop time", fmt_sec(stop_total), "h:mm:ss"),
            ("Run time", fmt_sec(run_sec), "h:mm:ss"),
            ("Availability (1 - stop/span)", f"{avail:.1f}" if span else "", "%"),
            ("Cycle efficiency (target/avg)", f"{eff:.1f}" if avg else "", "%"),
        ]:
            w.writerow([k, v, u])

        w.writerow([])
        w.writerow(["[CROSS CHECK]", "Value", "Note"])
        w.writerow(["Glass - Pickup confirmations", net - zone_net["paper"],
                    "0 = ทุกแผ่นมีการหยิบกระดาษคลุม (ถ้าตั้ง ROI paper)"])
        bt = int(cfg.get("batch_target") or 0)
        if bt:
            w.writerow(["Glass - Pallet x batch", net - zone_net["pallet"] * bt,
                        f"batch {bt} แผ่น/ครั้ง (ประมาณ, ถ้าตั้ง ROI pallet)"])

        w.writerow([])
        w.writerow(["[HOURLY]", "Glass", "Avg cycle", "Min", "Max", "Median", "Stop count", "Stop min",
                    "Paper", "Pallet"])
        hours = OrderedDict((h, []) for h in range(24))
        for r in cnt_rows:
            hours[int(r["hour"])].append(r)
        zh = {z: Counter() for z in zone_rows}
        for z, rs in zone_rows.items():
            for r in rs:
                zh[z][int(r["hour"])] += int(r["delta"] or 0)
        for h, rs in hours.items():
            if not rs and not zh["paper"][h] and not zh["pallet"][h]:
                continue
            nv = [float(r["cycle_sec"]) for r in rs if r["cycle_status"] == "NORMAL" and r["cycle_sec"]]
            st = [r for r in rs if r["cycle_status"] == "STOP"]
            w.writerow([f"{h:02d}:00-{h:02d}:59", sum(int(r["delta"]) for r in rs)] + _stats(nv) +
                       [len(st), f"{sum(float(r['stop_sec'] or 0) for r in st) / 60:.1f}",
                        zh["paper"][h], zh["pallet"][h]])

        w.writerow([])
        w.writerow(["[SHIFT]", "Glass", "Avg cycle", "Min", "Max", "Median", "Stop count", "Stop min",
                    "Paper", "Pallet"])
        for s in ("A", "B"):
            rs = [r for r in cnt_rows if r["shift"] == s]
            zp = sum(int(r["delta"] or 0) for r in zone_rows["paper"] if r["shift"] == s)
            zl = sum(int(r["delta"] or 0) for r in zone_rows["pallet"] if r["shift"] == s)
            if not rs and not zp and not zl:
                continue
            nv = [float(r["cycle_sec"]) for r in rs if r["cycle_status"] == "NORMAL" and r["cycle_sec"]]
            st = [r for r in rs if r["cycle_status"] == "STOP"]
            w.writerow([f"Shift {s}", sum(int(r["delta"]) for r in rs)] + _stats(nv) +
                       [len(st), f"{sum(float(r['stop_sec'] or 0) for r in st) / 60:.1f}", zp, zl])

        w.writerow([])
        w.writerow(["[BATCH]", "Count", "Start", "End", "Duration", "Avg cycle", "Stop count"])
        batches = OrderedDict()
        for r in cnt_rows:
            batches.setdefault(r["batch_no"], []).append(r)
        for b, rs in batches.items():
            nv = [float(r["cycle_sec"]) for r in rs if r["cycle_status"] == "NORMAL" and r["cycle_sec"]]
            t0 = datetime.strptime(rs[0]["datetime"], "%Y-%m-%d %H:%M:%S")
            t1 = datetime.strptime(rs[-1]["datetime"], "%Y-%m-%d %H:%M:%S")
            w.writerow([f"Batch {b}", sum(int(r["delta"]) for r in rs), rs[0]["time"], rs[-1]["time"],
                        fmt_sec((t1 - t0).total_seconds()),
                        f"{statistics.mean(nv):.1f}" if nv else "",
                        sum(1 for r in rs if r["cycle_status"] == "STOP")])

        w.writerow([])
        w.writerow(["[STOP LIST]", "Resume at", "Cycle sec", "Stop sec", "Stop h:mm:ss", "Batch"])
        for i, r in enumerate(stops, 1):
            w.writerow([i, r["time"], r["cycle_sec"], r["stop_sec"],
                        fmt_sec(float(r["stop_sec"] or 0)), r["batch_no"]])

        w.writerow([])
        w.writerow(["[DETAIL]", "Time", "Zone", "Event", "Delta", "Batch", "Batch count", "Total",
                    "Cycle/interval sec", "Status", "Stop sec"])
        det = [r for r in allrows if r["event"] != "BATCH_END"]
        for i, r in enumerate(det, 1):
            w.writerow([i, r["time"], r["zone"], r["event"], r["delta"], r["batch_no"], r["batch_count"],
                        r["total"], r["cycle_sec"], r["cycle_status"], r["stop_sec"]])
    return out
