"""Source handling, analysis, training, and report coordination."""

import copy
import hashlib
import os
import threading
import time
from datetime import (
    datetime,
)
import cv2
import core
from core import (
    save_cfg,
    FrameGrabber,
    ZoneAnalyzer,
    PackCounter,
    make_daily_report,
    train_zone,
    save_sample,
    ZONE_ORDER,
    ZONE_INFO,
    SNAP_DIR,
)
import print_count_verify as pcv



class Engine:
    def __init__(self, cfg, notify=print):
        self.cfg = cfg
        self.notify = notify
        self.zones = {z: ZoneAnalyzer(cfg, z) for z in ZONE_ORDER}
        self.cnt = PackCounter(cfg)
        self.grab, self.frame = None, None
        self.m = {}
        self.clock_time = time.time()
        self.last_fid = -1
        self.refs = {}
        self.training = None          # (zone, thread, result-holder)
        # ---- print-job count verification
        pv = cfg.get("print_verify") or {}
        if pv.get("transport") == "remote":          # ตัดสินบน Raspberry Pi (USB OTG gate) / จอนี้แสดงผล+ปุ่ม
            self.print_gate = pcv.RemoteGate(cfg, self.screen_count, notify=notify)
        else:
            self.print_gate = pcv.PrintGate(cfg, self.screen_count, notify=notify)
        try:
            self.print_gate.start()
        except Exception as e:
            notify(f"Print check start error: {e}", "error")
        self.count_server = None
        if pv.get("transport") == "remote" or (pv.get("count_server") or {}).get("enabled"):
            try:                                      # ให้ Pi อ่านเลขบนจอ:  GET http://<PC>:8765/count
                self.count_server = pcv.CountServer(self.count_info, pv.get("count_server") or {}).start()
            except Exception as e:
                notify(f"Count server error: {e}", "error")

    def count_info(self):
        c = self.cnt
        return {"screen_count": self.screen_count(), "batch": c.batch, "batch_no": c.batch_no,
                "last_batch": getattr(c, "last_batch_count", 0), "total": c.total,
                "source": (self.cfg.get("print_verify") or {}).get("screen_count_source", "auto"),
                "line": self.cfg.get("line_name", "")}

    def screen_count(self):
        """ค่าบนจอที่ใช้เทียบกับงานพิมพ์  (print_verify.screen_count_source)
        batch      = จำนวนใน BATCH ปัจจุบัน (cnt.batch)
        last_batch = batch ที่เพิ่งปิด (cnt.last_batch_count)
        total      = TOTAL GLASS PACKED TODAY (cnt.total)
        auto       = batch ถ้า > 0  ไม่งั้นใช้ last_batch (กรณี auto new batch รีเซ็ตเป็น 0 ก่อนพิมพ์ฉลาก)"""
        c = self.cnt
        src = self.cfg.get("print_verify", {}).get("screen_count_source", "auto")
        if src == "total":
            return c.total
        if src == "batch":
            return c.batch
        if src == "last_batch":
            return getattr(c, "last_batch_count", 0) or None
        return c.batch if c.batch > 0 else (getattr(c, "last_batch_count", 0) or None)

    def pallet_source_key(self):
        if self.grab.is_file:
            return "file:" + os.path.normcase(os.path.realpath(self.grab.src)).replace("\\", "/")
        # Stream addresses can contain credentials.
        return "camera:" + hashlib.sha256(str(self.grab.src).encode()).hexdigest()

    def roi_snapshot(self):
        profile = {z: copy.deepcopy(self.cfg["zones"][z]["roi"]) for z in ZONE_ORDER}
        profile["_glass"] = {k: copy.deepcopy(v) for k, v in self.cfg["zones"]["glass"].items() if k != "roi"}
        return profile

    def restore_glass_detection(self, profile):
        baseline = self.cfg.setdefault("default_glass_detection", {
            k: copy.deepcopy(v) for k, v in self.cfg["zones"]["glass"].items() if k != "roi"})
        roi = self.cfg["zones"]["glass"]["roi"]
        self.cfg["zones"]["glass"] = copy.deepcopy(profile.get("_glass", baseline))
        self.cfg["zones"]["glass"]["roi"] = roi

    def save_zone_roi(self, zone):
        if self.grab is not None:
            self.cfg.setdefault("roi_by_source", {})[self.pallet_source_key()] = self.roi_snapshot()
        if zone == "pallet" and self.grab is not None:
            self.cfg["pallet_roi_by_source"][self.pallet_source_key()] = self.cfg["zones"][zone]["roi"]
        save_cfg(self.cfg)

    def save_roi_preset(self, name):
        self.cfg.setdefault("roi_presets", {})[name] = self.roi_snapshot()
        save_cfg(self.cfg)

    def apply_saved_rois(self, key):
        frames = self.cfg.get("roi_presets", {})
        if key not in frames:
            return False
        self.restore_glass_detection(frames[key])
        for zone in ZONE_ORDER:
            self.cfg["zones"][zone]["roi"] = copy.deepcopy(frames[key][zone])
            self.zones[zone].reset()
        self.m.clear()
        self.cnt.reset_state()
        self.cnt.reset_cycle_ref()
        if self.grab is not None:
            self.cfg.setdefault("roi_by_source", {})[self.pallet_source_key()] = copy.deepcopy(frames[key])
        save_cfg(self.cfg)
        self.notify("Saved ROI applied", "ok")
        return True

    def open_source(self, src):
        if not src:
            return False
        if self.grab:
            self.grab.release()
        g = FrameGrabber(src)
        if not g.opened:
            g.release()
            self.grab = None
            self.notify(f"Cannot open: {src}", "error")
            return False
        self.grab = g
        pallet = self.cfg["zones"]["pallet"]
        fallback = self.cfg.setdefault("default_pallet_roi", pallet["roi"])
        profiles = self.cfg.setdefault("pallet_roi_by_source", {})
        pallet["roi"] = profiles.get(self.pallet_source_key(), fallback)
        defaults = self.cfg.setdefault("default_zone_rois", {
            z: copy.deepcopy(self.cfg["zones"][z]["roi"]) for z in ZONE_ORDER})
        frames = self.cfg.setdefault("roi_by_source", {})
        key = self.pallet_source_key()
        if key not in frames:
            frames[key] = copy.deepcopy(defaults)
            if key in profiles:
                frames[key]["pallet"] = copy.deepcopy(profiles[key])
        self.restore_glass_detection(frames[key])
        for z in ZONE_ORDER:
            self.cfg["zones"][z]["roi"] = copy.deepcopy(frames[key][z])
        if g.is_file:
            self.cfg["_test_dir"] = os.path.join(core.BASE, "video_tests", datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        else:
            self.cfg.pop("_test_dir", None)
        self.cfg["source"] = src
        self.cnt = PackCounter(self.cfg)
        self.clock_time = time.time()
        if g.is_file:
            self.cfg["last_video_dir"] = os.path.dirname(os.path.abspath(src))
        else:
            self.cfg["last_camera"] = src
        save_cfg(self.cfg)
        self.frame, self.m, self.last_fid = None, {}, -1
        for z in self.zones.values():
            z.reset()
        self.cnt.reset_state()
        self.cnt.reset_cycle_ref()
        self.cnt.ev(("Video: " + os.path.basename(src)) if g.is_file else f"Camera: {src}")
        return True

    def step(self, now=None):
        now = now or time.time()
        old = self.cnt.rollover()
        if old:
            self.report([old], open_file=False)
        if not self.grab:
            return False
        ok, fid, fr = self.grab.read()
        if fr is not None:
            self.frame = fr
        if fid == self.last_fid or fr is None:
            return False
        if self.grab.is_file:
            now = fid / self.grab.fps
        self.clock_time = now
        self.last_fid = fid
        counted = False
        for z in ("paper", "glass", "pallet"):
            za = self.zones[z]
            m = za.measure(fr)
            if m is None:
                self.m.pop(z, None)
                continue
            self.m[z] = m
            if z == "glass":
                if self.cnt.update(m, now):
                    counted = True
                    print(f"[COUNT] glass total={self.cnt.total} batch={self.cnt.batch} "
                          f"cycle={self.cnt.last_cycle} {self.cnt.last_status}")
            elif self.cnt.zones[z].update(m, now):
                print(f"[COUNT] {z} total={self.cnt.zones[z].total}")
        return counted

    def calib(self, which):
        za = self.zones["glass"]
        if self.frame is None or not self.cfg["zones"]["glass"].get("roi"):
            self.notify("Set ROI Glass first", "error")
            return
        if which == "paper":
            za.learn_paper_color(self.frame)
        v = za.measure(self.frame)["paper"]
        self.refs[which] = v
        txt = f"Calib {which.upper()} = {v:.2f}"
        if "paper" in self.refs and "glass" in self.refs:
            gap = self.refs["paper"] - self.refs["glass"]
            if gap > 0.15:
                self.cfg["paper_hi"] = round(self.refs["paper"] - 0.30 * gap, 3)
                self.cfg["paper_lo"] = round(self.refs["glass"] + 0.30 * gap, 3)
                txt += f"  ->  hi {self.cfg['paper_hi']}  lo {self.cfg['paper_lo']}"
            else:
                txt += "  (difference too small!)"
        save_cfg(self.cfg)
        self.cnt.ev(txt)
        self.notify(txt, "info")

    def set_count_basis(self, placed):
        zone = self.cfg["zones"]["glass"]
        if bool(zone.get("count_on_placement")) == bool(placed):
            return
        zone["count_on_placement"] = bool(placed)
        self.save_zone_roi("glass")
        self.cnt.ev("Count when glass placed" if placed else "Count when covered")

    def set_auto_new_batch(self, enabled):
        self.cfg["auto_new_batch"] = bool(enabled)
        save_cfg(self.cfg)
        self.cnt.finish_full_batch()

    def set_batch_target(self, n):
        if n != self.cfg.get("batch_target"):
            self.cfg["batch_target"] = n
            self.cnt.finish_full_batch()
            save_cfg(self.cfg)
            self.cnt.ev(f"Batch size -> {n}")
            self.notify(f"Batch size = {n} sheets", "info")

    def set_roi(self, zone, pts_norm):
        self.cfg["zones"][zone]["roi"] = [[round(x, 4), round(y, 4)] for x, y in pts_norm]
        self.save_zone_roi(zone)
        self.zones[zone].reset()
        self.cnt.reset_state()
        self.notify(f"ROI {ZONE_INFO[zone]['title']} saved", "ok")

    def clear_roi(self, zone):
        self.cfg["zones"][zone]["roi"] = None
        self.save_zone_roi(zone)
        self.zones[zone].reset()
        self.m.pop(zone, None)
        self.cnt.reset_state()
        self.notify(f"ROI {ZONE_INFO[zone]['title']} removed", "info")

    def set_mode(self, zone, mode):
        if mode == "svm" and not self.zones[zone].clf.ok:
            self.notify(f"{ZONE_INFO[zone]['title']}: no trained model yet", "error")
            return False
        self.cfg["zones"][zone]["mode"] = mode
        save_cfg(self.cfg)
        self.zones[zone].clf.hist.clear()
        self.cnt.ev(f"{ZONE_INFO[zone]['title']} mode -> {mode.upper()}")
        return True

    def capture(self, zone, cls):
        if self.frame is None:
            return None
        c = self.zones[zone].crop(self.frame)
        if c is None:
            return None
        return save_sample(zone, cls, c)

    def auto_label(self, zone):
        """label จาก RULE (ใช้ bootstrap) : glass = PAPER/GLASS/BUSY,  paper/pallet = IDLE/BUSY"""
        m = self.m.get(zone)
        if m is None:
            return None
        if zone == "glass":
            return "BUSY" if m["moving"] else m["rule"]
        return m["rule"]

    def start_train(self, zone, kind):
        if self.training:
            return False
        res = {}

        def job():
            try:
                res.update(train_zone(zone, kind, norm=self.cfg.get("svm_normalize", False)))
            except Exception as e:
                res.update(ok=False, msg=str(e))

        th = threading.Thread(target=job, daemon=True)
        self.training = (zone, th, res)
        th.start()
        return True

    def poll_train(self):
        if not self.training:
            return None
        zone, th, res = self.training
        if th.is_alive():
            return None
        self.training = None
        if res.get("ok"):
            self.zones[zone].clf.load()
            self.cnt.ev(f"{ZONE_INFO[zone]['title']} SVM trained  val {res['val_acc'] * 100:.1f}%")
        return zone, res

    def snapshot(self):
        if self.frame is None:
            return
        os.makedirs(SNAP_DIR, exist_ok=True)
        p = os.path.join(SNAP_DIR, f"snap_{datetime.now():%Y%m%d_%H%M%S}.jpg")
        cv2.imwrite(p, self.frame)
        self.notify("Snapshot saved: " + os.path.basename(p), "ok")

    def report(self, dates, open_file=True):
        made = [p for p in (make_daily_report(d, self.cfg) for d in dates) if p]
        if not made:
            self.notify("No data for: " + ", ".join(dates), "error")
            return []
        self.notify("Report saved: " + ", ".join(os.path.basename(p) for p in made), "ok")
        self.cnt.ev(f"Report x{len(made)}")
        if open_file and self.cfg.get("open_report_after") and os.name == "nt":
            try:
                os.startfile(made[-1])
            except Exception:
                pass
        return made

    def shutdown(self):
        try:
            self.print_gate.stop()
            if self.count_server:
                self.count_server.stop()
        except Exception:
            pass
        if self.grab:
            self.grab.release()
        self.report([self.cnt.day], open_file=False)
