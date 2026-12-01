#!/usr/bin/env python3
"""Vẽ dashboard mức dùng Claude + dòng tiền + dù lượn + AQI cho Kindle Paperwhite 11th gen (1236x1648, xám).

Dữ liệu thật (dùng trong GitHub Actions):
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN  (biến môi trường)
    python render.py --out _site/dashboard.png

Xem trước bằng dữ liệu mẫu:
    python render.py --sample sample.json --out preview.png
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- cấu hình
PW, PH = 1236, 1648   # điểm ảnh thật của màn Kindle
# Phóng to toàn bộ bố cục (chữ + khoảng cách). 1.0 = cỡ gốc, 1.3 = to hơn 30%.
SCALE = float(os.environ.get("DASH_SCALE", "1.3"))
W, H = round(PW / SCALE), round(PH / SCALE)   # kích thước "logic" dùng khi bố trí
TZ = ZoneInfo(os.environ.get("DASH_TZ", "Asia/Ho_Chi_Minh"))
# Bỏ qua các lịch có tên trong danh sách này (phân tách bằng dấu phẩy)
# Bố cục: trabo1 = ngày + thời tiết ở đầu (bản gốc) · trabo2 = bỏ đầu trang, mục Claude to ở trên cùng
TITLE = os.environ.get("DASH_TITLE") or "Claude's Trà Bô"   # tiêu đề bố cục trabo2
LAYOUT = os.environ.get("DASH_LAYOUT", "dashboardtrabo1").lower().replace("dashboard", "")
SKIP_CALENDARS = {s.strip() for s in os.environ.get("DASH_SKIP_CALENDARS", "").split(",") if s.strip()}

FONT_DIR = Path(__file__).parent / "fonts"
BLACK, DARK, MID, LIGHT, PALE, WHITE = 0, 60, 120, 180, 225, 255
MARGIN = round(72 / SCALE ** 0.5)   # lề tăng ít hơn chữ để không phí chỗ

THU = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for p in (FONT_DIR / f"Inter-{weight}.otf",
              Path(f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if weight in ('Bold', 'SemiBold') else ''}.ttf")):
        if p.exists():
            return ImageFont.truetype(str(p), round(size * SCALE))
    return ImageFont.load_default(round(size * SCALE))


class ScaledDraw:
    """Vẽ theo toạ độ logic, tự nhân SCALE sang điểm ảnh thật (chữ vẫn nét căng)."""

    def __init__(self, img):
        self._img = img
        self._d = ImageDraw.Draw(img)

    @staticmethod
    def _xy(v):
        if isinstance(v, (list, tuple)) and v and isinstance(v[0], (list, tuple)):
            return [(x * SCALE, y * SCALE) for x, y in v]
        return [c * SCALE for c in v]

    @staticmethod
    def _kw(kw):
        for k in ("width", "radius"):
            if k in kw:
                kw[k] = max(1, round(kw[k] * SCALE))
        return kw

    def textlength(self, text, font):
        return self._d.textlength(text, font=font) / SCALE

    def text(self, xy, text, **kw):
        self._d.text((xy[0] * SCALE, xy[1] * SCALE), text, **kw)

    def line(self, xy, **kw):
        self._d.line(self._xy(xy), **self._kw(kw))

    def polygon(self, xy, **kw):
        self._d.polygon(self._xy(xy), **self._kw(kw))

    def ellipse(self, xy, **kw):
        self._d.ellipse(self._xy(xy), **self._kw(kw))

    def rounded_rectangle(self, xy, **kw):
        self._d.rounded_rectangle(self._xy(xy), **self._kw(kw))


# ---------------------------------------------------------------- dữ liệu
@dataclass
class Event:
    title: str
    start: datetime | None  # None = cả ngày
    end: datetime | None
    location: str = ""
    calendar: str = ""

    @property
    def all_day(self) -> bool:
        return self.start is None


@dataclass
class Task:
    title: str
    due: date | None
    list_name: str = ""
    notes: str = ""


def _google_session():
    import requests

    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return s


def _get_all(s, url, params=None):
    params = dict(params or {})
    while True:
        r = s.get(url, params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        yield from data.get("items", [])
        if not data.get("nextPageToken"):
            return
        params["pageToken"] = data["nextPageToken"]


def fetch_google(today: date) -> tuple[list[Event], list[Task]]:
    s = _google_session()
    t0 = datetime.combine(today, time.min, TZ)
    t1 = t0 + timedelta(days=2)

    events: list[Event] = []
    for cal in _get_all(s, "https://www.googleapis.com/calendar/v3/users/me/calendarList"):
        name = cal.get("summaryOverride") or cal.get("summary", "")
        if name in SKIP_CALENDARS or cal.get("selected") is False:
            continue
        for e in _get_all(s, f"https://www.googleapis.com/calendar/v3/calendars/{cal['id']}/events", {
            "timeMin": t0.isoformat(), "timeMax": t1.isoformat(),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 100,
        }):
            if e.get("status") == "cancelled":
                continue
            if any(a.get("self") and a.get("responseStatus") == "declined" for a in e.get("attendees", [])):
                continue
            st, en = e.get("start", {}), e.get("end", {})
            if "dateTime" in st:
                start = datetime.fromisoformat(st["dateTime"]).astimezone(TZ)
                end = datetime.fromisoformat(en["dateTime"]).astimezone(TZ)
                events.append(Event(e.get("summary", "(Không tiêu đề)"), start, end, e.get("location", ""), name))
            else:
                d0, d1 = date.fromisoformat(st["date"]), date.fromisoformat(en["date"])
                # mỗi ngày của sự kiện cả ngày -> ghi lại ngày bắt đầu bằng end=None, start=None
                for i in range((d1 - d0).days):
                    d = d0 + timedelta(days=i)
                    if today <= d <= today + timedelta(days=1):
                        ev = Event(e.get("summary", "(Không tiêu đề)"), None, None, e.get("location", ""), name)
                        ev.__dict__["day"] = d
                        events.append(ev)

    tasks: list[Task] = []
    for tl in _get_all(s, "https://tasks.googleapis.com/tasks/v1/users/@me/lists"):
        for t in _get_all(s, f"https://tasks.googleapis.com/tasks/v1/lists/{tl['id']}/tasks", {
            "showCompleted": "false", "showHidden": "false", "maxResults": 100,
        }):
            if not t.get("title", "").strip():
                continue
            due = date.fromisoformat(t["due"][:10]) if t.get("due") else None
            tasks.append(Task(t["title"].strip(), due, tl.get("title", ""), t.get("notes", "")))
    return events, tasks


def parse_payload(data: dict, today: date) -> tuple[list[Event], list[Task]]:
    """Đọc JSON từ Google Apps Script (apps_script.gs)."""
    events: list[Event] = []
    for e in data.get("events", []):
        name = e.get("calendar", "")
        if name in SKIP_CALENDARS:
            continue
        if e.get("allDay"):
            d0 = date.fromisoformat(e["startDate"])
            d1 = date.fromisoformat(e.get("endDate") or e["startDate"])
            if d1 <= d0:
                d1 = d0 + timedelta(days=1)
            d = d0
            while d < d1:
                if today <= d <= today + timedelta(days=1):
                    ev = Event(e["title"], None, None, e.get("location", ""), name)
                    ev.__dict__["day"] = d
                    events.append(ev)
                d += timedelta(days=1)
        else:
            start = datetime.fromisoformat(e["start"].replace("Z", "+00:00")).astimezone(TZ)
            end = datetime.fromisoformat(e["end"].replace("Z", "+00:00")).astimezone(TZ)
            events.append(Event(e["title"], start, end, e.get("location", ""), name))
    tasks = [Task(t["title"], date.fromisoformat(t["due"]) if t.get("due") else None,
                  t.get("list", ""), t.get("notes", "")) for t in data.get("tasks", [])]
    return events, tasks


def fetch_elevenlabs() -> dict | None:
    """% credit ElevenLabs đã dùng trong kỳ. Cần secret ELEVENLABS_API_KEY (key chỉ cần quyền User: Read)."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        return None
    import requests
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key}, timeout=30)
        r.raise_for_status()
        j = r.json()
        used, limit = j.get("character_count"), j.get("character_limit")
        if not limit:
            return None
        reset = j.get("next_character_count_reset_unix")
        res = {"utilization": used * 100 / limit, "used": used, "limit": limit,
               "resets_at": datetime.fromtimestamp(reset, TZ).isoformat() if reset else None}
        print(f"ElevenLabs: {res['utilization']:.1f}% ({used:,}/{limit:,} credit)")
        return res
    except Exception as e:  # không để lỗi ElevenLabs làm hỏng cả dashboard
        print("ElevenLabs lỗi:", e)
        return None


def fetch_appscript(url: str, today: date) -> tuple[list[Event], list[Task]]:
    import requests

    r = requests.get(url, timeout=60)
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        raise SystemExit(f"Apps Script báo lỗi: {data['error']} (kiểm tra token trong DATA_URL)")
    global CLAUDE_USAGE, MONEY
    CLAUDE_USAGE = data.get("claude")
    MONEY = parse_money(data.get("money"))
    if CLAUDE_USAGE:
        fb = _find_fable(CLAUDE_USAGE)
        print("Fable:", f"{fb.get('utilization')}%" if fb else "không thấy trong số liệu")
    return parse_payload(data, today)


# ---------------------------------------------------------------- tiền về (Shopee aff + Facebook)
MONEY: dict | None = None   # {date: (shopee_vnd, facebook_usd)} từ file pixoo_*.csv trong Drive PIXOO_DATA
USD_VND = float(os.environ.get("DASH_USD_VND", "25200"))
MONEY_H = 244   # chiều cao khối 3 cột Dòng tiền ONLINE (chưa tính tiêu đề + biểu đồ)


def parse_money(m: dict | None) -> dict | None:
    """Đọc CSV ngay,shopee_vnd,facebook_usd (Apps Script lấy file mới nhất trong thư mục PIXOO_DATA)."""
    if not m or not m.get("csv"):
        print("Tiền về:", (m or {}).get("error") or "không có số liệu")
        return None
    rows = {}
    for ln in m["csv"].splitlines()[1:]:
        p = [x.strip() for x in ln.split(",")]
        if len(p) < 3:
            continue
        try:
            rows[date.fromisoformat(p[0])] = (float(p[1]) if p[1] else None, float(p[2]) if p[2] else None)
        except ValueError:
            continue
    if not rows:
        return None
    print(f"Tiền về: {m.get('file')} ({len(rows)} ngày, tới {max(rows)})")
    return rows


def fmt_vnd(v: float) -> str:
    """Dưới 1 triệu hiện K (370K), từ 1 triệu hiện tr (1,25tr)."""
    if v < 1e6:
        return f"{round(v / 1000):,}K".replace(",", ".")
    t = v / 1e6
    s = f"{t:.2f}" if t < 10 else f"{t:.1f}" if t < 100 else f"{t:.0f}"
    return s.rstrip("0").rstrip(".").replace(".", ",") + "tr"


def _money_sum(rows, d0: date, d1: date) -> tuple[float, float]:
    sh = fb = 0.0
    d = d0
    while d <= d1:
        s, f = rows.get(d, (None, None))
        sh += s or 0
        fb += (f or 0) * USD_VND
        d += timedelta(days=1)
    return sh, fb


def draw_money(d, y: int, bottom: int) -> int:
    rows = MONEY
    both = [k for k, (s, f) in rows.items() if s is not None and f is not None]
    end = max(both) if both else max(rows)   # Shopee trễ 1–2 ngày → tính tới ngày cả hai đều có số
    y = section_title(d, y, "Dòng tiền ONLINE", f"tới {end.day}/{end.month}")

    # ---- 3 cột: ngày cuối / 7 ngày / 28 ngày. Mỗi cột: tổng to, % so kỳ trước,
    #      thanh tỷ trọng (đen = Shopee, xám = Facebook) và 2 dòng Shopee / Facebook rõ ràng
    cols = [(f"Ngày {end.day}/{end.month}", 1), ("7 ngày", 7), ("28 ngày", 28)]
    gap = 26
    cw = (W - 2 * MARGIN - 2 * gap) / 3
    fl, fv, fc = font("Medium", 24), font("Bold", 62), font("SemiBold", 21)
    fn, fa = font("Regular", 23), font("Bold", 26)
    first = min(rows)
    for i, (lab, n) in enumerate(cols):
        x = MARGIN + i * (cw + gap)
        x1 = x + cw
        sh, fb = _money_sum(rows, end - timedelta(days=n - 1), end)
        tot = sh + fb
        if i:
            d.line([(x - gap / 2, y + 4), (x - gap / 2, y + MONEY_H - 30)], fill=PALE, width=2)
        d.text((x, y), lab, font=fl, fill=MID)
        d.text((x, y + 28), fmt_vnd(tot), font=fv, fill=BLACK)
        p0 = end - timedelta(days=2 * n - 1)
        if p0 >= first:   # chỉ so khi có đủ số của kỳ trước
            prev = sum(_money_sum(rows, p0, end - timedelta(days=n)))
            if prev > 0:
                ch = (tot - prev) / prev * 100
                d.text((x, y + 104), f"{'▲' if ch >= 0 else '▼'} {abs(ch):.0f}% so kỳ trước", font=fc, fill=DARK)
        by = y + 140   # thanh tỷ trọng Shopee / Facebook
        d.rounded_rectangle([x, by, x1, by + 16], radius=8, fill=LIGHT)
        if tot > 0 and sh > 0:
            d.rounded_rectangle([x, by, x + max(16, cw * sh / tot), by + 16], radius=8, fill=BLACK)
        for k, (name, v, col) in enumerate((("Shopee", sh, BLACK), ("Facebook", fb, LIGHT))):
            ry = by + 32 + k * 36
            d.rounded_rectangle([x, ry + 5, x + 16, ry + 21], radius=3, fill=col,
                                outline=BLACK if col == LIGHT else None, width=1)
            d.text((x + 26, ry + 13), name, font=fn, fill=DARK, anchor="lm")
            d.text((x1, ry + 13), fmt_vnd(v), font=fa, fill=BLACK, anchor="rm")
    y += MONEY_H

    # ---- cột 14 ngày: đen = Shopee, xám = Facebook
    ch_h = bottom - y - 70
    if ch_h < 45:
        return y
    n = 14
    days = [end - timedelta(days=n - 1 - k) for k in range(n)]
    vals = [(rows.get(k, (None, None))[0] or 0, (rows.get(k, (None, None))[1] or 0) * USD_VND) for k in days]
    vmax = max((a + b for a, b in vals), default=0) or 1
    ch_h = min(ch_h, 320)
    base = y + 26 + ch_h
    leg = font("Regular", 21)
    d.text((MARGIN, y), "14 ngày", font=font("Medium", 22), fill=MID)
    lx = W - MARGIN
    for txt, col in (("Facebook", LIGHT), ("Shopee", BLACK)):
        lx -= d.textlength(txt, font=leg)
        d.text((lx, y), txt, font=leg, fill=DARK)
        lx -= 26
        d.rounded_rectangle([lx, y + 5, lx + 18, y + 23], radius=4, fill=col)
        lx -= 22
    slot = (W - 2 * MARGIN) / n
    bw = slot * 0.64
    top_i = max(range(n), key=lambda k: vals[k][0] + vals[k][1])
    fd = font("Regular", 19)
    for k, (dd, (sh, fb)) in enumerate(zip(days, vals)):
        x0 = MARGIN + k * slot + (slot - bw) / 2
        hs, hf = ch_h * sh / vmax, ch_h * fb / vmax
        if hs + hf > 0:
            d.rounded_rectangle([x0, base - hs - hf, x0 + bw, base], radius=3, fill=LIGHT)
            if hs > 0:
                d.rounded_rectangle([x0, base - hs, x0 + bw, base], radius=3, fill=BLACK)
        if k == top_i and sh + fb > 0:
            d.text((x0 + bw / 2, base - hs - hf - 6), fmt_vnd(sh + fb), font=font("SemiBold", 20), fill=BLACK, anchor="mb")
        d.text((x0 + bw / 2, base + 8), str(dd.day), font=fd, fill=BLACK if k == n - 1 else MID, anchor="mt")
    d.line([(MARGIN, base), (W - MARGIN, base)], fill=MID, width=2)
    return base + 40


# ---------------------------------------------------------------- mức dùng Claude
ELEVEN_USAGE: dict | None = None   # {"utilization": %, "resets_at": iso} credit ElevenLabs trong kỳ
CLAUDE_USAGE: dict | None = None   # {"five_hour": {"utilization", "resets_at"}, "seven_day": {...}, "fetched_at"}
THU_NGAN = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]


def _reset_label(iso: str | None, now: datetime) -> str:
    if not iso:
        return ""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ)
    except ValueError:
        return ""
    if t.date() == now.date():
        return f"đặt lại {t:%H:%M}"
    return f"đặt lại {THU_NGAN[t.weekday()]} {t:%H:%M}"


def draw_claude(d, y: int, usage: dict, now: datetime) -> int:
    """Hai thanh: phiên 5 giờ + giới hạn tuần. Trả về y mới."""
    f_lab, f_pct, f_small = font("Bold", 24), font("Bold", 30), font("Regular", 22)
    d.text((MARGIN, y), "CLAUDE", font=f_lab, fill=BLACK)
    fetched = usage.get("fetched_at")
    if fetched:
        try:
            ft = datetime.fromisoformat(fetched.replace("Z", "+00:00")).astimezone(TZ)
            age = (now - ft).total_seconds() / 3600
            if age > 2:
                note = f"số liệu cũ, lúc {ft:%H:%M %d/%m}"
                d.text((W - MARGIN - d.textlength(note, font=f_small), y + 2), note, font=f_small, fill=MID)
        except ValueError:
            pass
    y += 38
    gap = 40
    col_w = (W - 2 * MARGIN - gap) / 2
    for i, (key, name) in enumerate((("five_hour", "Phiên hiện tại"), ("seven_day", "Tuần này"))):
        x0 = MARGIN + i * (col_w + gap)
        v = (usage.get(key) or {})
        pct = v.get("utilization")
        pct_txt = "--" if pct is None else f"{round(pct)}%"
        d.text((x0, y), name, font=font("Medium", 24), fill=DARK)
        d.text((x0 + col_w - d.textlength(pct_txt, font=f_pct), y - 4), pct_txt, font=f_pct, fill=BLACK)
        by = y + 38
        d.rounded_rectangle([x0, by, x0 + col_w, by + 16], radius=8, outline=BLACK, width=2)
        if pct:
            fill_w = max(16, col_w * min(pct, 100) / 100)
            d.rounded_rectangle([x0, by, x0 + fill_w, by + 16], radius=8, fill=BLACK)
        d.text((x0, by + 24), _reset_label(v.get("resets_at"), now), font=f_small, fill=MID)
    return y + 92


def _remaining(iso: str | None, now: datetime) -> tuple[str, datetime | None]:
    """→ ("còn 2 giờ 05 phút", thời điểm đặt lại)"""
    if not iso:
        return "", None
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ)
    except ValueError:
        return "", None
    mins = max(0, int((t - now).total_seconds() // 60))
    days, rem = divmod(mins, 1440)
    hrs, m = divmod(rem, 60)
    if days:
        txt = f"còn {days} ngày {hrs} giờ"
    elif hrs:
        txt = f"còn {hrs} giờ {m:02d} phút"
    else:
        txt = f"còn {m} phút"
    return txt, t


def draw_claude_big(d, y: int, usage: dict | None, now: datetime) -> int:
    """Bố cục trabo2: Tuần này 1 khối rất to (số % gấp đôi) + hàng nhỏ Phiên 5 giờ | Fable."""
    # dòng tiêu đề: [logo.png nếu có trong repo] + "Claude's Trà Bô"
    x = MARGIN
    logo_path = next((p for p in Path(__file__).parent.iterdir() if p.name.lower() == "logo.png"), None)
    if logo_path:
        try:
            lg = Image.open(logo_path).convert("RGBA")
            lh = round(52 * SCALE)
            lg = lg.resize((max(1, round(lg.width * lh / lg.height)), lh), Image.LANCZOS)
            bg = Image.new("RGBA", lg.size, (255, 255, 255, 255))
            bg.alpha_composite(lg)
            d._img.paste(bg.convert("L"), (round(x * SCALE), round((y - 4) * SCALE)))
            x += lg.width / SCALE + 16
        except Exception as e:
            print("Không đọc được logo.png:", e)
    d.text((x, y + 22), TITLE, font=font("Bold", 42), fill=BLACK, anchor="lm")
    note, stale = "", False
    if usage and usage.get("fetched_at"):
        try:
            ft = datetime.fromisoformat(usage["fetched_at"].replace("Z", "+00:00")).astimezone(TZ)
            stale = (now - ft).total_seconds() > 7200
            note = (f"SỐ LIỆU CŨ · {ft:%H:%M %d/%m}" if stale else f"số liệu lúc {ft:%H:%M}")
        except ValueError:
            pass
    if note:
        fn = font("SemiBold" if stale else "Regular", 24)
        d.text((W - MARGIN - d.textlength(note, font=fn), y + 22), note, font=fn, fill=BLACK if stale else MID, anchor="lm")
    y += 12
    y += 48
    d.line([(MARGIN, y), (W - MARGIN, y)], fill=BLACK, width=6)
    y += 26
    if not usage:
        d.text((MARGIN, y), "Chưa có số liệu từ Mac mini.", font=font("Regular", 32), fill=MID)
        return y + 70

    week = usage.get("seven_day") or {}
    y = _claude_block(d, y, "Tuần này", week, now, timedelta(days=7), big=True)
    y += 4
    # hàng nhỏ: Phiên 5 giờ | Fable (| ElevenLabs nếu có số liệu)
    fable = _find_fable(usage)
    cols = [("Phiên 5 giờ", usage.get("five_hour") or {}, ""), ("Fable", fable, "chưa có số liệu Fable")]
    if ELEVEN_USAGE:
        cols.append(("ElevenLabs", ELEVEN_USAGE, ""))
    gap = 44 if len(cols) == 2 else 30
    col_w = (W - 2 * MARGIN - gap * (len(cols) - 1)) / len(cols)
    for i, (name, v, empty) in enumerate(cols):
        _claude_mini(d, MARGIN + i * (col_w + gap), y, col_w, name, v, now, empty=empty, compact=len(cols) > 2)
    return y + 140


def _find_fable(usage: dict) -> dict | None:
    """Tìm mức dùng Fable. API đặt nó trong danh sách "limits" (kind weekly_scoped,
    scope.model.display_name = "Fable"); Apps Script gửi kèm bản thô trong trường "raw"."""
    key = os.environ.get("DASH_FABLE_KEY", "").strip()
    if key and isinstance(usage.get(key), dict):
        return usage[key]
    limits = usage.get("limits")
    if limits is None and usage.get("raw"):
        try:
            limits = json.loads(usage["raw"]).get("limits")
        except (ValueError, AttributeError):
            limits = None
    for lim in limits or []:
        if not isinstance(lim, dict):
            continue
        scope = lim.get("scope") or {}
        name = ((scope.get("model") or {}).get("display_name") or "") if isinstance(scope, dict) else ""
        if "fable" in name.lower():
            return {"utilization": lim.get("percent"), "resets_at": lim.get("resets_at")}
    for k, v in usage.items():
        if isinstance(v, dict) and ("fable" in k.lower() or "mythos" in k.lower()):
            return v
    return None


def _pct_text(d, x, y, pct, fp):
    """Vẽ số % với các chữ số rộng bằng nhau (thẳng cột). y = tâm dọc."""
    pct_txt = "--" if pct is None else f"{round(pct):02d}%"
    cell = max(d.textlength(c, font=fp) for c in "0123456789")
    for c in pct_txt:
        cw = d.textlength(c, font=fp)
        if c.isdigit():
            d.text((x + (cell - cw) / 2, y), c, font=fp, fill=BLACK, anchor="lm")
            x += cell
        else:
            d.text((x, y), c, font=fp, fill=BLACK, anchor="lm")
            x += cw
    return x


def _status(pct):
    return ("Thoải mái" if pct < 50 else "Vừa phải" if pct < 80
            else "Sắp chạm giới hạn" if pct < 100 else "Đã hết, chờ đặt lại")


def _claude_block(d, y, name, v, now, span, big=False):
    """Khối to: số % rất to (gấp đôi) bên trái; bên phải tên + trạng thái + đặt lại; dưới là thanh dày toàn chiều ngang."""
    pct = v.get("utilization")
    left, reset_at = _remaining(v.get("resets_at"), now)
    elapsed = min(max(1 - (reset_at - now) / span, 0), 1) if reset_at else None
    fp = font("Bold", 208)
    x_end = _pct_text(d, MARGIN - 8, y + 84, pct, fp)
    rx = x_end + 34
    d.text((rx, y + 14), name.upper(), font=font("Bold", 34), fill=BLACK)
    if pct is not None:
        status = _status(pct)
        fs = font("SemiBold", 32)
        if pct >= 80:   # cảnh báo: chữ trắng trên nền đen
            sw = d.textlength(status, font=fs)
            d.rounded_rectangle([rx, y + 60, rx + sw + 32, y + 106], radius=23, fill=BLACK)
            d.text((rx + 16, y + 83), status, font=fs, fill=WHITE, anchor="lm")
        else:
            d.text((rx, y + 83), status, font=fs, fill=DARK, anchor="lm")
    fi = font("Medium", 26)
    if reset_at:
        when = f"{reset_at:%H:%M}" if reset_at.date() == now.date() else f"{THU_NGAN[reset_at.weekday()]} {reset_at:%H:%M}"
        d.text((rx, y + 124), f"đặt lại {when}", font=fi, fill=DARK, anchor="lm")
        d.text((rx, y + 158), left, font=fi, fill=DARK, anchor="lm")
    y += 182
    # thanh tuần: 1 thanh dài, 6 vạch mờ chia 7 ngày tính từ lúc đặt lại (mỗi ngày ≈ 14%).
    # Xám nhạt = thời gian đã trôi, đen = % đã dùng → đen vượt xám là đang dùng nhanh hơn thời gian.
    bx0, bx1 = MARGIN, W - MARGIN
    bar_w = bx1 - bx0
    bh, n = 50, 7
    r = bh // 2
    start = reset_at - span if reset_at else None
    today_i = min(int(elapsed * n), n - 1) if elapsed is not None else -1
    if elapsed:
        d.rounded_rectangle([bx0, y, bx0 + max(bh, bar_w * elapsed), y + bh], radius=r, fill=PALE)
    if pct:
        d.rounded_rectangle([bx0, y, bx0 + max(bh, bar_w * min(pct, 100) / 100), y + bh], radius=r, fill=BLACK)
    for k in range(1, n):          # vạch mờ ranh giới ngày (trên nền đen thì vẽ màu sáng)
        x = bx0 + bar_w * k / n
        on_black = pct and x < bx0 + bar_w * min(pct, 100) / 100
        d.line([(x, y + 9), (x, y + bh - 9)], fill=MID if on_black else LIGHT, width=3)
    d.rounded_rectangle([bx0, y, bx1, y + bh], radius=r, outline=BLACK, width=5)
    fl = font("Regular", 22)
    fb = font("Bold", 22)
    if start is not None:
        for i in range(n):
            cx = bx0 + bar_w * (i + 0.5) / n
            lab = THU_NGAN[(start + timedelta(days=i)).weekday()]
            if i == today_i:
                d.text((cx, y + bh + 8), "▲ " + lab, font=fb, fill=BLACK, anchor="mt")
            else:
                d.text((cx, y + bh + 8), lab, font=fl, fill=MID, anchor="mt")
    ty = y + bh + 40
    if pct is not None and reset_at:
        rem = max(0.0, 100 - pct)
        days_left = (reset_at - now).total_seconds() / 86400
        fc = font("Medium", 25)
        if pct >= 100:
            cap = "Đã dùng hết hạn mức tuần"
        elif days_left >= 1:
            cap = f"Còn {rem:.0f}% · {left.replace('còn ', '')} → ~{rem / days_left:.0f}%/ngày"
        else:
            cap = f"Còn {rem:.0f}% cho {left.replace('còn ', '')} cuối"
        d.text((bx0, ty), cap, font=fc, fill=BLACK)
        leg = "xám = thời gian đã trôi"
        fs2 = font("Regular", 20)
        if d.textlength(cap, font=fc) + d.textlength(leg, font=fs2) + 30 < bar_w:
            d.text((bx1 - d.textlength(leg, font=fs2), ty + 4), leg, font=fs2, fill=MID)
    return ty + 40


def _claude_mini(d, x0, y, w, name, v, now, empty="", compact=False):
    """Khối nhỏ trong 1 cột: tên + % · thanh mỏng · đặt lại. compact = 3 cột nên chữ nhỏ hơn."""
    v = v or {}
    pct = v.get("utilization")
    d.text((x0, y + (4 if compact else 0)), name, font=font("SemiBold", 26 if compact else 30), fill=DARK)
    fp = font("Bold", 40 if compact else 44)
    pct_txt = "--" if pct is None else f"{round(pct)}%"
    d.text((x0 + w - d.textlength(pct_txt, font=fp), y - 8), pct_txt, font=fp, fill=BLACK)
    by, bh = y + 50, 22
    d.rounded_rectangle([x0, by, x0 + w, by + bh], radius=bh // 2, outline=BLACK, width=3)
    if pct:
        fw = max(bh, w * min(pct, 100) / 100)
        d.rounded_rectangle([x0, by, x0 + fw, by + bh], radius=bh // 2, fill=BLACK)
    left, reset_at = _remaining(v.get("resets_at"), now)
    if reset_at:
        if reset_at - now > timedelta(days=7):      # hạn mức theo tháng (ElevenLabs): ghi ngày
            cap = f"đặt lại {reset_at:%d/%m}"
        else:
            when = f"{reset_at:%H:%M}" if reset_at.date() == now.date() else f"{THU_NGAN[reset_at.weekday()]} {reset_at:%H:%M}"
            cap = f"đặt lại {when}" if compact else f"đặt lại {when} · {left}"
    else:
        cap = empty if pct is None else ""
    fc = font("Regular", 21 if compact else 22)
    d.text((x0, by + bh + 10), fit(d, cap, fc, w), font=fc, fill=MID)


def load_sample(path: str, today: date) -> tuple[list[Event], list[Task]]:
    """Mẫu JSON: giờ dạng "HH:MM" tính theo hôm nay, "+1 HH:MM" là ngày mai; due là số ngày lệch."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))

    def parse(v):
        off = 0
        if v.startswith("+"):
            o, v = v.split(" ", 1)
            off = int(o)
        hh, mm = map(int, v.split(":"))
        return datetime.combine(today + timedelta(days=off), time(hh, mm), TZ)

    events = []
    for e in data.get("events", []):
        if "day" in e:
            ev = Event(e["title"], None, None, e.get("location", ""))
            ev.__dict__["day"] = today + timedelta(days=e["day"])
        else:
            ev = Event(e["title"], parse(e["start"]), parse(e["end"]), e.get("location", ""))
        events.append(ev)
    tasks = [Task(t["title"], today + timedelta(days=t["due"]) if t.get("due") is not None else None,
                  t.get("list", "")) for t in data.get("tasks", [])]
    return events, tasks


def event_day(e: Event) -> date:
    return e.__dict__.get("day") if e.all_day else e.start.date()


# ---------------------------------------------------------------- vẽ
def fit(d: ImageDraw.ImageDraw, text: str, f, max_w: int) -> str:
    if d.textlength(text, font=f) <= max_w:
        return text
    while text and d.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(d, text, f, max_w, max_lines=2):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=f) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fit(d, lines[-1] + " …", f, max_w)
    return [fit(d, l, f, max_w) for l in lines]


# ---------------------------------------------------------------- thời tiết
LAT = float(os.environ.get("DASH_LAT", "12.2388"))   # mặc định: Nha Trang
LON = float(os.environ.get("DASH_LON", "109.1967"))

WMO = {0: ("Trời quang", "sun"), 1: ("Nắng nhẹ", "sun"), 2: ("Có mây", "partly"), 3: ("Nhiều mây", "cloud"),
       45: ("Sương mù", "fog"), 48: ("Sương mù", "fog"), 51: ("Mưa phùn", "rain"), 53: ("Mưa phùn", "rain"),
       55: ("Mưa phùn", "rain"), 61: ("Mưa nhỏ", "rain"), 63: ("Mưa vừa", "rain"), 65: ("Mưa to", "rain"),
       80: ("Mưa rào", "rain"), 81: ("Mưa rào", "rain"), 82: ("Mưa rất to", "rain"),
       95: ("Dông", "storm"), 96: ("Dông, mưa đá", "storm"), 99: ("Dông, mưa đá", "storm")}


@dataclass
class Weather:
    temp: float
    code: int
    tmin: float
    tmax: float
    rain: int            # % khả năng mưa
    aqi: int | None = None

    @property
    def desc(self):
        return WMO.get(self.code, ("", "cloud"))[0]

    @property
    def icon(self):
        return WMO.get(self.code, ("", "cloud"))[1]


def fetch_weather() -> Weather | None:
    import requests
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": LAT, "longitude": LON, "timezone": str(TZ), "forecast_days": 1,
            "current": "temperature_2m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        }, timeout=20).json()
        w = Weather(r["current"]["temperature_2m"], r["current"]["weather_code"],
                    r["daily"]["temperature_2m_min"][0], r["daily"]["temperature_2m_max"][0],
                    r["daily"]["precipitation_probability_max"][0] or 0)
    except Exception as e:  # thời tiết lỗi thì vẫn vẽ phần còn lại
        print("Không lấy được thời tiết:", e)
        return None
    try:
        a = requests.get("https://air-quality-api.open-meteo.com/v1/air-quality", params={
            "latitude": LAT, "longitude": LON, "current": "us_aqi"}, timeout=20).json()
        w.aqi = round(a["current"]["us_aqi"])
    except Exception:
        pass
    return w


def aqi_label(v):
    for lim, name in ((50, "Tốt"), (100, "Trung bình"), (150, "Kém"), (200, "Xấu"), (300, "Rất xấu")):
        if v <= lim:
            return name
    return "Nguy hại"


# ---------------------------------------------------------------- bay dù lượn Hòn Én (ngày mai) + AQI 2 thành phố
FLY_LAT, FLY_LON, FLY_ELEV = 12.3138, 109.1508, 520   # điểm cất cánh Hòn Én (Nha Trang Open 2023), ~520 m
FLY_DIR = float(os.environ.get("DASH_FLY_DIR", "90"))   # cất cánh hướng ra biển → gió tốt thổi từ hướng Đông
FLY_TOL = float(os.environ.get("DASH_FLY_TOL", "60"))   # lệch quá ±60° coi như gió ngang/gió sau
FLY: dict | None = None    # {"date": "YYYY-MM-DD", "hours": [{"h", "wind", "dir", "gust", "rain", "mm", "code"}]}
AQI2: list | None = None   # [["Hà Nội", 152], ["Nha Trang", 45]]
AQI_CITIES = [("Hà Nội", 21.0285, 105.8542), ("Nha Trang", LAT, LON)]
HUONG = ["B", "ĐB", "Đ", "ĐN", "N", "TN", "T", "TB"]
AQI_H = 64


def fetch_fly(day: date) -> dict | None:
    """Dự báo theo giờ (6h–17h) ngày mai tại Hòn Én từ Open-Meteo: gió 10 m, gió giật, mưa."""
    import requests
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": FLY_LAT, "longitude": FLY_LON, "elevation": FLY_ELEV, "timezone": str(TZ),
            "start_date": day.isoformat(), "end_date": day.isoformat(),
            "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation_probability,precipitation,weather_code",
        }, timeout=20).json()
        h = r["hourly"]
        hours = []
        for i, t in enumerate(h["time"]):
            hh = int(t[11:13])
            if 6 <= hh <= 17:
                hours.append({"h": hh, "wind": h["wind_speed_10m"][i] or 0, "dir": h["wind_direction_10m"][i] or 0,
                              "gust": h["wind_gusts_10m"][i] or 0, "rain": h["precipitation_probability"][i] or 0,
                              "mm": h["precipitation"][i] or 0, "code": h["weather_code"][i] or 0})
        print("Dù lượn Hòn Én:", " ".join(f"{x['h']}h:{x['wind']:.0f}/{x['gust']:.0f}km/h@{x['dir']:.0f}°" for x in hours))
        return {"date": day.isoformat(), "hours": hours} if hours else None
    except Exception as e:
        print("Dù lượn lỗi:", e)
        return None


def fetch_aqi2() -> list:
    import requests
    out = []
    for name, la, lo in AQI_CITIES:
        try:
            a = requests.get("https://air-quality-api.open-meteo.com/v1/air-quality", params={
                "latitude": la, "longitude": lo, "current": "us_aqi"}, timeout=20).json()
            out.append([name, round(a["current"]["us_aqi"])])
        except Exception as e:
            print(f"AQI {name} lỗi:", e)
            out.append([name, None])
    print("AQI:", out)
    return out


def fly_check(x: dict) -> tuple[int, list[str]]:
    """→ (2 = bay được / 1 = cân nhắc / 0 = không bay, lý do). Ngưỡng ước lượng cho bay đôi, chỉ để tham khảo."""
    w, g, rain = x["wind"], x["gust"], x.get("rain") or 0
    off = abs((x["dir"] - FLY_DIR + 180) % 360 - 180)
    bad, warn = [], []
    if x.get("code", 0) >= 95:
        bad.append("dông")
    if (x.get("mm") or 0) >= 0.5 or rain >= 60:
        bad.append("mưa")
    elif rain >= 30:
        warn.append("có thể mưa")
    if w > 25:
        bad.append("gió mạnh")
    elif w > 18:
        warn.append("gió khá mạnh")
    elif w < 4:
        warn.append("gió yếu")
    if g > 32:
        bad.append("giật mạnh")
    elif g > 24:
        warn.append("gió giật")
    if off > FLY_TOL:
        (bad if w > 12 else warn).append("gió lệch hướng")
    return (0, bad) if bad else ((1, warn) if warn else (2, []))


def fly_status(x: dict) -> int:
    return fly_check(x)[0]


def _arrow(d, cx, cy, deg_from, size, fill):
    """Mũi tên chỉ hướng gió thổi TỚI (gió từ deg_from)."""
    import math
    b = math.radians((deg_from + 180) % 360)
    vx, vy = math.sin(b), -math.cos(b)
    px, py = -vy, vx
    tip = (cx + vx * size / 2, cy + vy * size / 2)
    tail = (cx - vx * size / 2, cy - vy * size / 2)
    base = (tip[0] - vx * size * 0.45, tip[1] - vy * size * 0.45)
    d.line([tail, base], fill=fill, width=4)
    d.polygon([tip, (base[0] + px * size * 0.28, base[1] + py * size * 0.28),
               (base[0] - px * size * 0.28, base[1] - py * size * 0.28)], fill=fill)


def draw_fly(d, y: int, bottom: int) -> int:
    day = date.fromisoformat(FLY["date"])
    hrs = FLY["hours"]
    st = [fly_status(x) for x in hrs]
    y = section_title(d, y, "Dù lượn Hòn Én · ngày mai", f"{THU_NGAN[day.weekday()]} {day.day}/{day.month}")

    # ---- kết luận: cửa sổ "bay được" dài nhất
    best, i = (0, 0, 0), 0
    while i < len(st):
        if st[i] == 2:
            j = i
            while j + 1 < len(st) and st[j + 1] == 2:
                j += 1
            if j - i + 1 > best[0]:
                best = (j - i + 1, i, j)
            i = j + 1
        else:
            i += 1
    if best[0] >= 2:
        verdict, a, b = "BAY ĐƯỢC", best[1], best[2]
    elif any(s >= 1 for s in st):
        ok = [k for k, s in enumerate(st) if s >= 1]
        verdict, a, b = "CÂN NHẮC", ok[0], ok[-1]
    else:
        verdict, a, b = "KHÔNG BAY", 0, len(hrs) - 1
    fb = font("Bold", 34)
    bw = d.textlength(verdict, font=fb) + 40
    d.rounded_rectangle([MARGIN, y, MARGIN + bw, y + 52], radius=26,
                        fill=BLACK if verdict == "BAY ĐƯỢC" else WHITE, outline=BLACK, width=4)
    d.text((MARGIN + bw / 2, y + 26), verdict, font=fb, fill=WHITE if verdict == "BAY ĐƯỢC" else BLACK, anchor="mm")
    import math
    from collections import Counter
    seg = hrs[a:b + 1] if verdict == "BAY ĐƯỢC" else hrs
    winds = [x["wind"] for x in seg]
    ang = math.degrees(math.atan2(sum(math.sin(math.radians(x["dir"])) for x in seg),
                                  sum(math.cos(math.radians(x["dir"])) for x in seg))) % 360
    main_dir = HUONG[round(ang / 45) % 8]   # hướng gió trung bình (tính theo vòng tròn)
    if verdict == "BAY ĐƯỢC":
        l1 = f"{hrs[a]['h']}h–{hrs[b]['h'] + 1}h"
    else:   # nêu lý do hay gặp nhất trong ngày
        why = Counter(r for x in hrs for r in fly_check(x)[1]).most_common(2)
        l1 = " · ".join(r for r, _ in why) or "không hợp"
    l2 = (f"gió {main_dir} {min(winds):.0f}–{max(winds):.0f} km/h · giật {max(x['gust'] for x in seg):.0f}"
          f" · mưa {max(x['rain'] for x in seg):.0f}%")
    x0 = MARGIN + bw + 24
    d.text((x0, y + 2), l1, font=font("Bold", 28), fill=BLACK)
    d.text((x0, y + 34), fit(d, l2, font("Regular", 22), W - MARGIN - x0), font=font("Regular", 22), fill=DARK)
    y += 64

    # ---- dải theo giờ: giờ / ô có mũi tên hướng gió + tốc độ (đen = bay được, xám = cân nhắc, trắng = không)
    n = len(hrs)
    slot = (W - 2 * MARGIN) / n
    cw = slot - 6
    fh, fs = font("Regular", 19), font("Bold", 22)
    for k, (x, s) in enumerate(zip(hrs, st)):
        cx = MARGIN + k * slot + slot / 2
        d.text((cx, y), f"{x['h']}h", font=fh, fill=MID, anchor="mt")
        c0, c1 = cx - cw / 2, cx + cw / 2
        fill, txt = (BLACK, WHITE) if s == 2 else ((LIGHT, BLACK) if s == 1 else (WHITE, MID))
        d.rounded_rectangle([c0, y + 26, c1, y + 74], radius=8, fill=fill, outline=BLACK if s == 0 else None, width=2)
        _arrow(d, cx, y + 39, x["dir"], 18, txt)
        d.text((cx, y + 62), f"{x['wind']:.0f}", font=fs, fill=txt, anchor="mm")
    y += 82
    if bottom - y >= 26:
        d.text((MARGIN, y), "đen = bay được · xám = cân nhắc · trắng = không · số = gió km/h · chỉ để tham khảo",
               font=font("Regular", 18), fill=MID)
        y += 26
    return y


def draw_aqi2(d, y: int) -> int:
    """2 ô AQI cạnh nhau (cao 64): tên thành phố, số AQI, mức Tốt / Trung bình / Kém…; trên 100 thì ô nền đen."""
    n = len(AQI2)
    gap = 26
    cw = (W - 2 * MARGIN - gap * (n - 1)) / n
    for i, (name, v) in enumerate(AQI2):
        x0 = MARGIN + i * (cw + gap)
        x1 = x0 + cw
        bad = v is not None and v > 100
        fg = WHITE if bad else BLACK
        d.rounded_rectangle([x0, y, x1, y + AQI_H], radius=14, fill=BLACK if bad else WHITE, outline=BLACK, width=3)
        d.text((x0 + 18, y + AQI_H / 2), f"AQI {name}", font=font("Medium", 24), fill=PALE if bad else DARK, anchor="lm")
        lab = aqi_label(v) if v is not None else ""
        fl, fn = font("SemiBold", 24), font("Bold", 40)
        lw = d.textlength(lab, font=fl)
        d.text((x1 - 18, y + AQI_H / 2), lab, font=fl, fill=fg, anchor="rm")
        d.text((x1 - 18 - lw - 14, y + AQI_H / 2), "–" if v is None else str(v), font=fn, fill=fg, anchor="rm")
    return y + AQI_H


def draw_icon(d, kind, cx, cy, s):
    """Icon thời tiết đơn giản, nét đen, hợp e-ink. s = bán kính cơ sở."""
    import math

    def sun(x, y, r):
        d.ellipse([x - r, y - r, x + r, y + r], outline=BLACK, width=6)
        for i in range(8):
            a = i * math.pi / 4
            d.line([(x + math.cos(a) * r * 1.45, y + math.sin(a) * r * 1.45),
                    (x + math.cos(a) * r * 1.9, y + math.sin(a) * r * 1.9)], fill=BLACK, width=6)

    def cloud(x, y, w, fill=WHITE):
        h = w * 0.55
        parts = [(x - w * .30, y + h * .05, w * .28), (x + w * .02, y - h * .25, w * .34), (x + w * .32, y + h * .08, w * .24)]
        for px, py, r in parts:  # viền
            d.ellipse([px - r - 6, py - r - 6, px + r + 6, py + r + 6], fill=BLACK)
        d.rounded_rectangle([x - w * .58 - 6, y - 6, x + w * .56 + 6, y + h * .45 + 6], radius=int(h * .3), fill=BLACK)
        for px, py, r in parts:
            d.ellipse([px - r, py - r, px + r, py + r], fill=fill)
        d.rounded_rectangle([x - w * .58, y, x + w * .56, y + h * .45], radius=int(h * .3), fill=fill)

    if kind == "sun":
        sun(cx, cy, s * .55)
    elif kind == "partly":
        sun(cx + s * .35, cy - s * .35, s * .42)
        cloud(cx - s * .1, cy + s * .1, s * 1.5)
    elif kind in ("cloud", "fog"):
        cloud(cx, cy - s * .1, s * 1.7)
        if kind == "fog":
            for i in range(3):
                d.line([(cx - s * .8, cy + s * .55 + i * 16), (cx + s * .8, cy + s * .55 + i * 16)], fill=BLACK, width=6)
    else:  # rain / storm
        cloud(cx, cy - s * .3, s * 1.7)
        if kind == "storm":
            d.polygon([(cx, cy + s * .25), (cx - s * .25, cy + s * .75), (cx, cy + s * .7),
                       (cx - s * .15, cy + s * 1.1), (cx + s * .3, cy + s * .55), (cx + s * .05, cy + s * .58)], fill=BLACK)
        else:
            for i in (-1, 0, 1):
                x = cx + i * s * .45
                d.line([(x + 8, cy + s * .35), (x - 8, cy + s * .8)], fill=BLACK, width=7)


# ---------------------------------------------------------------- vẽ
def section_title(d, y, text, right=""):
    f = font("Bold", 28)
    d.text((MARGIN, y), text.upper(), font=f, fill=BLACK)
    if right:
        fr = font("Medium", 26)
        d.text((W - MARGIN - d.textlength(right, font=fr), y + 2), right, font=fr, fill=MID)
    d.line([(MARGIN, y + 44), (W - MARGIN, y + 44)], fill=BLACK, width=3)
    return y + 62


def hm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def due_tag(t: Task, today: date):
    if not t.due:
        return ""
    if t.due < today:
        return "Quá hạn"
    if t.due == today:
        return "Hôm nay"
    if t.due == today + timedelta(days=1):
        return "Ngày mai"
    return f"{t.due.day}/{t.due.month}"


def render(events: list[Event], tasks: list[Task], now: datetime, weather: Weather | None = None) -> Image.Image:
    from lunar import solar_to_lunar, year_name

    today = now.date()
    img = Image.new("L", (PW, PH), WHITE)
    d = ScaledDraw(img)
    f_sub = font("Regular", 28)

    if LAYOUT == "trabo2":
        # ============ TRABO2: không có đầu trang, Claude to ở trên cùng
        y = draw_claude_big(d, 40, CLAUDE_USAGE, now)
        d.line([(MARGIN, y - 20), (W - MARGIN, y - 20)], fill=PALE, width=2)
        y += 14
    else:
        # ============ HEADER: ngày + âm lịch | thời tiết
        y = 56
        d.text((MARGIN, y), THU[today.weekday()], font=font("Bold", 88), fill=BLACK)
        d.text((MARGIN, y + 112), f"{today.day} tháng {today.month}, {today.year}", font=font("SemiBold", 38), fill=DARK)
        ld, lm, ly, leap = solar_to_lunar(today.day, today.month, today.year)
        lunar_txt = f"Âm lịch {ld}/{lm}{' nhuận' if leap else ''} · năm {year_name(ly)}"
        d.text((MARGIN, y + 164), lunar_txt, font=f_sub, fill=MID)

        if weather:
            right = W - MARGIN
            ft = font("Bold", 96)
            t = f"{round(weather.temp)}°"
            tw = d.textlength(t, font=ft)
            d.text((right - tw, y - 6), t, font=ft, fill=BLACK)
            draw_icon(d, weather.icon, int(right - tw - 85), y + 52, 62)
            l1 = f"{weather.desc} · {round(weather.tmin)}–{round(weather.tmax)}°"
            l2 = f"Mưa {weather.rain}%" + (f" · AQI {weather.aqi} {aqi_label(weather.aqi)}" if weather.aqi is not None else "")
            fw = font("Medium", 28)
            d.text((right - d.textlength(l1, font=fw), y + 124), l1, font=fw, fill=DARK)
            d.text((right - d.textlength(l2, font=f_sub), y + 164), l2, font=f_sub, fill=MID)
        y += 222
        d.line([(MARGIN, y), (W - MARGIN, y)], fill=BLACK, width=6)
        y += 32

        # ============ MỨC DÙNG CLAUDE (nếu Mac mini có gửi số liệu)
        if CLAUDE_USAGE:
            y = draw_claude(d, y, CLAUDE_USAGE, now)
            d.line([(MARGIN, y), (W - MARGIN, y)], fill=PALE, width=2)
            y += 28

    # ---- V12: bỏ lịch hôm nay; dưới mục Claude là Dòng tiền → Dù lượn Hòn Én ngày mai → AQI Hà Nội / Nha Trang
    footer_y = H - 56
    aqi_h = AQI_H + 14 if AQI2 else 0
    fly_h = 62 + 64 + 82 if FLY else 0
    if MONEY:
        y = draw_money(d, y, footer_y - fly_h - aqi_h - 30) + 8
    if FLY:
        y = draw_fly(d, y, footer_y - aqi_h - 6) + 8
    elif not MONEY:
        d.text((MARGIN, y), "Chưa có dự báo dù lượn.", font=f_sub, fill=MID)
        y += 50
    if AQI2:
        draw_aqi2(d, max(y, footer_y - aqi_h))

    # ============ FOOTER
    d.line([(MARGIN, footer_y), (W - MARGIN, footer_y)], fill=LIGHT, width=2)
    d.text((MARGIN, footer_y + 16), (f"{THU[today.weekday()]} {today.day}/{today.month} · " if LAYOUT == "trabo2" else "") + f"Cập nhật {now.strftime('%H:%M %d/%m')}", font=font("Regular", 24), fill=MID)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site/dashboard.png")
    ap.add_argument("--sample", help="file JSON dữ liệu mẫu (không gọi Google)")
    ap.add_argument("--layout", help="dashboardtrabo1 | dashboardtrabo2 (mặc định lấy từ DASH_LAYOUT)")
    ap.add_argument("--now", help="giả lập thời điểm, vd 2026-11-03T10:30")
    args = ap.parse_args()

    global LAYOUT, CLAUDE_USAGE, ELEVEN_USAGE, MONEY, FLY, AQI2
    if args.layout:
        LAYOUT = args.layout.lower().replace("dashboard", "")
    now = datetime.fromisoformat(args.now).replace(tzinfo=TZ) if args.now else datetime.now(TZ)
    if args.sample:
        events, tasks = load_sample(args.sample, now.date())
        sample = json.loads(Path(args.sample).read_text(encoding="utf-8"))
        w = sample.get("weather")
        weather = Weather(**w) if w else None
        CLAUDE_USAGE = sample.get("claude")
        ELEVEN_USAGE = sample.get("elevenlabs")
        MONEY = parse_money(sample.get("money"))
        FLY, AQI2 = sample.get("fly"), sample.get("aqi2")
    else:
        if os.environ.get("DATA_URL"):
            events, tasks = fetch_appscript(os.environ["DATA_URL"], now.date())
        else:
            events, tasks = fetch_google(now.date())
        weather = fetch_weather()
        ELEVEN_USAGE = fetch_elevenlabs()
        FLY = fetch_fly(now.date() + timedelta(days=1))
        AQI2 = fetch_aqi2()
    img = render(events, tasks, now, weather)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, optimize=True)
    print(f"Đã lưu {out} ({len(events)} sự kiện, {len(tasks)} việc, thời tiết: {'có' if weather else 'không'})")


if __name__ == "__main__":
    main()
