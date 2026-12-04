# -*- coding: utf-8 -*-
"""Theo dõi bình chọn "Thí sinh được yêu thích nhất qua ảnh" - Bệnh viện Sản Nhi Nghệ An.

Chạy:  python theo_doi.py            (thu số 10 phút một lần, mở http://localhost:8765)
       python theo_doi.py --phut 5   (đổi chu kỳ thu số)
       python theo_doi.py --mot-lan  (thu một lần rồi thoát)

Số liệu lấy từ trang công khai của từng bài dự thi, không cần đăng nhập Facebook.
Điểm = cảm xúc x1 + bình luận x2 + chia sẻ x3 (theo thể lệ của Ban Tổ chức).
"""
import argparse, json, os, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY = os.path.join(HERE, "lich-su.jsonl")
PAGE = "https://www.facebook.com/BvsannhiNA/posts/"
VN = timezone(timedelta(hours=7))
DEADLINE = "2026-12-10T12:00:00+07:00"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 30 bài dự thi đăng lúc 08:00 ngày 04/12/2026 trên fanpage.
POST_IDS = """1603035718526591 1603103085186521 1603101301853366 1603099878520175
1603098285187001 1603096721853824 1603094935187336 1603093475187482 1603091998520963
1603078248522338 1603076345189195 1603045928525570 1603042331859263 1603041168526046
1603039405192889 1603038605192969 1603037515193078 1603032511860245 1603031618527001
1603030558527107 1603029585193871 1603028161860680 1603027038527459 1603025815194248
1603024305194399 1603022661861230 1603021008528062 1603018845194945 1603017715195058
1603015281861968""".split()

INFO = {}          # post_id -> {sbd, ten, khoa, tieu_de}
LOCK = threading.Lock()
STATE = {"dang_thu": False, "loi": [], "chu_ky_phut": 10}


def fetch(pid):
    out = subprocess.run(
        ["curl", "-sL", "--compressed", "--max-time", "60", "-A", UA,
         "-H", "Accept: text/html,application/xhtml+xml",
         "-H", "Accept-Language: vi,en;q=0.8",
         "-H", "Sec-Fetch-Mode: navigate", "-H", "Sec-Fetch-Site: none",
         "-H", "Sec-Fetch-Dest: document", PAGE + pid],
        capture_output=True, timeout=90)
    return out.stdout.decode("utf-8", "replace")


def num(pattern, html):
    m = re.search(pattern, html)
    return int(m.group(1)) if m else None


def parse_title(html):
    # Trang còn nhúng các bài khác của fanpage; bài chính luôn đứng đầu tiên.
    m = re.search(r'"text":"((?:[^"\\]|\\.){0,12}SBD(?:[^"\\]|\\.){40,})"', html)
    if not m:
        return None
    best = m.group(1)
    try:
        text = json.loads('"' + best + '"')
    except Exception:
        return None
    text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    line = text.strip().split("\n")[0]
    info = {"tieu_de": line.strip()}
    m = re.search(r"SBD\s*(\d+)", line)
    info["sbd"] = int(m.group(1)) if m else 0
    m = re.search(
        r"T[ÔO]I\s+L[ÀA]\s+(.+?)\s*[–\-!,:]+\s*((?:KHOA|PH[ÒO]NG|TRUNG\s*T[ÂA]M|ĐƠN\s*VỊ).+?)"
        r"(?:\s*[,–\-!.]+\s*BỆNH\s*VIỆN.*)?$", line, re.I)
    if m:
        info["ten"] = m.group(1).strip().title()
        khoa = re.sub(r"\s*[,–\-!.]*\s*BỆNH\s*VIỆN\s*SẢN\s*NHI.*$", "", m.group(2), flags=re.I)
        info["khoa"] = khoa.strip(" !,.-–").capitalize()
    else:
        info["ten"], info["khoa"] = line.strip(), ""
    return info


def collect_one(pid):
    for attempt in range(2):
        try:
            html = fetch(pid)
            r = num(r'"reaction_count":\{"count":(\d+)', html)
            c = num(r'"comment_rendering_instance":\{"comments":\{"total_count":(\d+)', html)
            if c is None:
                c = num(r'"comments":\{"total_count":(\d+)', html)
            s = num(r'"share_count":\{"count":(\d+)', html)
            if r is None or c is None or s is None:
                raise ValueError("không đọc được số trên trang")
            if pid not in INFO:
                info = parse_title(html)
                if info:
                    INFO[pid] = info
            return pid, [r, c, s]
        except Exception as e:  # thử lại một lần rồi bỏ qua bài này ở lượt đo
            err = str(e)
            time.sleep(2)
    return pid, err


def collect():
    with LOCK:
        if STATE["dang_thu"]:
            return
        STATE["dang_thu"] = True
    try:
        with ThreadPoolExecutor(4) as ex:
            results = list(ex.map(collect_one, POST_IDS))
        ok = {p: v for p, v in results if isinstance(v, list)}
        STATE["loi"] = [p for p, v in results if not isinstance(v, list)]
        if ok:
            if STATE["loi"]:  # bài đọc lỗi thì giữ số của lượt đo trước
                hist = load_history()
                if hist:
                    for p in STATE["loi"]:
                        if p in hist[-1]["d"]:
                            ok[p] = hist[-1]["d"][p]
            snap = {"t": datetime.now(VN).isoformat(timespec="seconds"), "d": ok}
            with open(HISTORY, "a", encoding="utf-8") as f:
                f.write(json.dumps(snap) + "\n")
            with open(os.path.join(HERE, "thi-sinh.json"), "w", encoding="utf-8") as f:
                json.dump(INFO, f, ensure_ascii=False, indent=1)
            if STATE.get("day"):
                push()
        print(f"[{datetime.now(VN):%H:%M:%S}] đo xong {len(ok)}/30 bài"
              + (f", lỗi {len(STATE['loi'])}" if STATE["loi"] else ""), flush=True)
    finally:
        STATE["dang_thu"] = False


def git(*a):
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True, timeout=120)


def push():
    """Đẩy lịch sử đo lên GitHub để trang công khai có số mới."""
    try:
        git("add", "lich-su.jsonl", "thi-sinh.json")
        git("commit", "-m", "do " + datetime.now(VN).strftime("%d/%m %H:%M"))
        git("pull", "--no-rebase", "--no-edit")   # gộp với số do máy chủ GitHub đo (nếu có)
        r = git("push")
        if r.returncode:
            print("Chưa đẩy được lên GitHub:", r.stderr.strip()[-200:], flush=True)
    except Exception as e:
        print("Lỗi khi đẩy lên GitHub:", e, flush=True)


def load_history():
    snaps = []
    if os.path.exists(HISTORY):  # sắp theo giờ đo vì file có thể được gộp từ hai nguồn
        with open(HISTORY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        snaps.append(json.loads(line))
                    except Exception:
                        pass
    snaps.sort(key=lambda x: x["t"])
    return snaps


def payload():
    info = dict(INFO)
    p = os.path.join(HERE, "thi-sinh.json")
    if os.path.exists(p):
        try:
            saved = json.load(open(p, encoding="utf-8"))
            for k, v in saved.items():
                info.setdefault(k, v)
        except Exception:
            pass
    return {"thi_sinh": info, "lich_su": load_history(), "han": DEADLINE,
            "chu_ky_phut": STATE["chu_ky_phut"], "loi": STATE["loi"],
            "link": PAGE, "bay_gio": datetime.now(VN).isoformat(timespec="seconds")}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/data.json"):
            body = json.dumps(payload(), ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        elif self.path.startswith("/do-ngay"):
            # Link có thể được chia sẻ ra ngoài: không cho đo dồn dập quá 2 phút một lần.
            if time.time() - STATE.get("lan_do_tay", 0) > 120:
                STATE["lan_do_tay"] = time.time()
                threading.Thread(target=collect, daemon=True).start()
            body, ctype = b'{"ok":true}', "application/json"
        else:
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                body = f.read()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phut", type=float, default=10, help="số phút giữa hai lần đo")
    ap.add_argument("--cong", type=int, default=int(os.environ.get("PORT", 8765)))
    ap.add_argument("--mot-lan", action="store_true")
    ap.add_argument("--day", action="store_true", help="đẩy số lên GitHub sau mỗi lần đo")
    a = ap.parse_args()
    STATE["chu_ky_phut"] = a.phut
    STATE["day"] = a.day
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if a.mot_lan:
        collect()
        return

    def loop():
        while True:
            try:
                moi = False
                if a.day:  # máy chủ GitHub vừa đo thì máy tính không đo trùng
                    git("pull", "--no-rebase", "--no-edit")
                    h = load_history()
                    if h:
                        tuoi = datetime.now(VN) - datetime.fromisoformat(h[-1]["t"])
                        moi = tuoi < timedelta(minutes=8)
                if not moi:
                    collect()
            except Exception as e:
                print("Lỗi khi đo:", e, flush=True)
            time.sleep(a.phut * 60)

    threading.Thread(target=loop, daemon=True).start()
    print(f"Mở báo cáo tại http://localhost:{a.cong}  (đo {a.phut:g} phút một lần, Ctrl+C để dừng)",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.cong), Handler).serve_forever()


if __name__ == "__main__":
    main()
