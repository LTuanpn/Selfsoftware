# -*- coding: utf-8 -*-
r"""
SelfService Agent GUI - Pro Dashboard (PySide6)
pip install PySide6 requests

API không đổi:
  - GET  {server}/api/softwares
  - POST http://127.0.0.1:8765/run  body: {"soft_id":"...","action":"install|uninstall"}
"""
from __future__ import annotations  # giúp annotation không cần tên có sẵn runtime
from typing import TYPE_CHECKING, Any, cast
import os, sys, json, platform, requests, time, subprocess
from datetime import datetime
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
os.environ["QT_SCALE_FACTOR_ROUNDING_POLICY"] = "RoundPreferFloor"
os.environ.setdefault("QT_OPENGL", "angle")
os.environ.setdefault("QT_ANGLE_PLATFORM", "d3d11")  # hoặc 'warp' nếu muốn software qua ANGLE
# Có thể vẫn để fallback compositing off nếu từng gặp lỗi
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu-compositing")
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtWidgets import QAbstractItemView,QHeaderView 
from PySide6 import QtNetwork
from PySide6.QtCore import QLockFile, QStandardPaths
# from PySide6.QtWebEngineWidgets import QWebEngineView 
# from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
import ctypes
from ctypes import wintypes

if TYPE_CHECKING:
    # chỉ cho trình phân tích tĩnh (Pylance) thấy type, KHÔNG chạy lúc runtime
    from PySide6.QtWebEngineWidgets import QWebEngineView as _QWEV
    from PySide6.QtWebEngineCore import QWebEngineSettings as _QWES, QWebEngineProfile as _QWEP
    QWebEngineView = _QWEV
    QWebEngineSettings = _QWES
    QWebEngineProfile = _QWEP
else:
    # đặt placeholder để tên tồn tại ở runtime trước khi _ensure_webengine() nạp thật
    QWebEngineView = cast(Any, None)
    QWebEngineSettings = cast(Any, None)
    QWebEngineProfile = cast(Any, None)
    
HOSTNAME   = platform.node()
CONF_FILE  = r"C:\Users\Public\config.json"
DEFAULT_CFG = {"token": "please-change-this", "server_url": "http://127.0.0.1:5050"}

# # (tuỳ chọn, giúp tránh NameError khi check isinstance)
# from typing import Any, cast
# QWebEngineView = cast(Any, None)
# QWebEngineSettings = cast(Any, None)
# QWebEngineProfile = cast(Any, None)

def _ensure_webengine():
    """Import Qt WebEngine khi cần, tránh kéo Chromium lúc khởi động app."""
    global QWebEngineView, QWebEngineSettings, QWebEngineProfile

    # Nếu đã nạp class thật rồi thì thôi
    try:
        if isinstance(QWebEngineView, type):
            return
    except NameError:
        # tên chưa tồn tại -> sẽ import bên dưới
        pass

    # Đặt cờ an toàn GPU trước khi import WebEngine (tuỳ bạn giữ hay bỏ)
    import os
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS",
        "--disable-gpu --disable-gpu-compositing --disable-webgl --in-process-gpu"
    )
    os.environ.setdefault("QT_OPENGL", "software")

    # Import thật các lớp WebEngine
    from PySide6.QtWebEngineWidgets import QWebEngineView as _QWEV
    from PySide6.QtWebEngineCore import QWebEngineSettings as _QWES, QWebEngineProfile as _QWEP

    QWebEngineView = _QWEV
    QWebEngineSettings = _QWES
    QWebEngineProfile = _QWEP

# ================= Config & API =================
def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CONF_FILE):
        try:
            with open(CONF_FILE, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("[WARN] config.json:", e)
    return cfg

def api_get_catalog():
    cfg = load_cfg()
    server = cfg.get("server_url", DEFAULT_CFG["server_url"]).rstrip("/")
    headers = {"Authorization": f"Bearer {cfg.get('token', DEFAULT_CFG['token'])}"}
    r = requests.get(f"{server}/api/softwares", headers=headers, timeout=12)
    r.raise_for_status()
    return r.json()

def api_get_menuagent_tree():
    """GET /api/menuagent/tree -> trả JSON cây MenuAgent (folder cấp 1 + files)."""
    cfg = load_cfg()
    server = cfg.get("server_url", DEFAULT_CFG["server_url"]).rstrip("/")
    headers = {"Authorization": f"Bearer {cfg.get('token', DEFAULT_CFG['token'])}"}
    url = f"{server}/api/menuagent/tree"
    try:
        r = requests.get(url, headers=headers, timeout=6)
        if r.status_code == 200:
            return r.json()
        return None
    except Exception as e:
        print("[WARN] menuagent_tree:", e)
        return None


def api_get_menuagent_icon(folder: str) -> QtGui.QIcon:
    cfg = load_cfg()
    server = cfg.get("server_url", DEFAULT_CFG["server_url"]).rstrip("/")
    token  = cfg.get("token", DEFAULT_CFG["token"])
    headers = {"Authorization": f"Bearer {token}"}
    url = f"{server}/api/menuagent/icon"
    try:
        r = requests.get(
            url,
            headers=headers,
            params={"folder": folder, "token": cfg.get("token", DEFAULT_CFG["token"])},  # <-- thêm dòng này
            timeout=6
        )
        # print("ICON", r.status_code, r.headers.get("Content-Type"), len(r.content), r.url)
        # Kỳ vọng: 200, image/*, >0, .../api/menuagent/icon?folder=...&token=...
        if r.status_code == 200 and r.content:
            # 1) Thử nạp trực tiếp bằng QPixmap (nhanh nhất)
            ba = QtCore.QByteArray(r.content)
            pm = QtGui.QPixmap()
            if pm.loadFromData(ba):
                # print("ICON decode via QPixmap OK:", folder)
                return QtGui.QIcon(pm)
            else:
                # print("ICON decode via QPixmap FAILED:", folder)
                pass
            # 2) Nếu QPixmap thất bại (thiếu plugin PNG), fallback sang Pillow
            try:
                from PIL import Image
                import io
                pil = Image.open(io.BytesIO(r.content)).convert("RGBA")
                w, h = pil.size
                data = pil.tobytes("raw", "RGBA")
                qimg = QtGui.QImage(data, w, h, QtGui.QImage.Format_RGBA8888)
                pm2 = QtGui.QPixmap.fromImage(qimg)
                if not pm2.isNull():
                    return QtGui.QIcon(pm2)
            except Exception as e:
                print("[WARN] Pillow decode failed:", e)

    except Exception as e:
        print("[WARN] menuagent_icon:", e)
    # fallback: icon chữ cái
    pm = QtGui.QPixmap(48, 48); pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setBrush(QtGui.QColor("#1F2937")); p.setPen(QtCore.Qt.NoPen)
    p.drawEllipse(0,0,48,48)
    p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF")))
    f = QtGui.QFont("Segoe UI", 18, QtGui.QFont.Bold); p.setFont(f)
    ch = (folder[:1] or "M").upper()
    p.drawText(pm.rect(), QtCore.Qt.AlignCenter, ch)
    p.end()
    return QtGui.QIcon(pm)


def build_menuagent_download_url(path: str) -> str:
    cfg = load_cfg()
    server = cfg.get("server_url", DEFAULT_CFG["server_url"]).rstrip("/")
    token = cfg.get("token", DEFAULT_CFG["token"])
    ts = int(time.time())
    return (
        f"{server}/api/menuagent/download"
        f"?path={requests.utils.quote(path)}"
        f"&token={requests.utils.quote(token)}"
        f"&ts={ts}"
    )


def api_run(soft_id, action):
    cfg = load_cfg()
    headers = {"Authorization": f"Bearer {cfg.get('token', DEFAULT_CFG['token'])}"}
    r = requests.post(
        "http://127.0.0.1:8765/run",
        json={"soft_id": soft_id, "action": action},
        headers=headers, timeout=3600
    )
    r.raise_for_status()
    return r.json()
# === Run user command locally (UI path) ===
def _run_user_cmd(cmd: str):
    """
    Chạy lệnh ở quyền USER trực tiếp từ UI, trả về dict cùng 'shape' để
    tái sử dụng _on_action_ok: {status, exit_code, stdout, stderr}
    """
    try:
        # Ẩn console window trên Windows (nếu có)
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.Popen(
            cmd, shell=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, creationflags=creation
        )
        out, err = p.communicate()
        return {
            "status": "ok",
            "exit_code": int(p.returncode or 0),
            "stdout": out or "",
            "stderr": err or "",
        }
    except Exception as e:
        return {
            "status": "ok",
            "exit_code": 1,
            "stdout": "",
            "stderr": str(e),
        }

# === Gradient text label for title ===
class GradientTitleLabel(QtWidgets.QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._c1 = QtGui.QColor("#6366F1")  # indigo-500
        self._c2 = QtGui.QColor("#06B6D4")  # cyan-500
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setObjectName("appTitle")  # giữ objectName để không ảnh hưởng layout/QSS

    def setGradient(self, c1: str, c2: str):
        self._c1 = QtGui.QColor(c1)
        self._c2 = QtGui.QColor(c2)
        self.update()

    def minimumSizeHint(self):
        fm = QtGui.QFontMetrics(self.font())
        return QtCore.QSize(fm.horizontalAdvance(self.text()), fm.height())

    def paintEvent(self, e: QtGui.QPaintEvent):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        grad = QtGui.QLinearGradient(0, 0, self.width(), 0)
        grad.setColorAt(0.0, self._c1)
        grad.setColorAt(1.0, self._c2)
        brush = QtGui.QBrush(grad)

        path = QtGui.QPainterPath()
        fm = QtGui.QFontMetrics(self.font())
        x = 0
        y = fm.ascent()
        path.addText(x, y, self.font(), self.text())

        p.translate(0, (self.height() - fm.height()) / 2)
        p.fillPath(path, brush)


# ================= Fancy widgets =================
class GlassCard(QtWidgets.QFrame):
    def __init__(self, parent=None, blur=False):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self._bg = QtGui.QColor(255, 255, 255, 210 if blur else 235)
        self._radius = 18
        eff = QtWidgets.QGraphicsDropShadowEffect(blurRadius=24, xOffset=0, yOffset=8)
        eff.setColor(QtGui.QColor(17,24,39,70))
        self.setGraphicsEffect(eff)

    def paintEvent(self, _):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = self.rect().adjusted(1,1,-1,-1)
        path = QtGui.QPainterPath(); path.addRoundedRect(r, self._radius, self._radius)
        p.fillPath(path, self._bg)

class StatCard(GlassCard):
    def __init__(self, title, ca="#6366F1", cb="#22D3EE", value=0):
        super().__init__(blur=True)
        self._on_click = None

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)

        bar = QtWidgets.QFrame(); bar.setFixedHeight(6)
        bar.setStyleSheet(
            f"border-radius:4px;"
            f"background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {ca},stop:1 {cb});"
        )

        self.t = QtWidgets.QLabel(title); self.t.setObjectName("kpiTitle")
        self.v = QtWidgets.QLabel("0");   self.v.setObjectName("kpiValue")

        # YÊU CẦU: số to gấp đôi + bỏ nền
        base = self.font().pointSizeF()
        f = self.v.font(); f.setPointSizeF(base * 2.0); f.setBold(True)
        self.v.setFont(f)
        self.t.setStyleSheet("background:transparent;")
        self.v.setStyleSheet("background:transparent;")

        lay.addWidget(bar); lay.addSpacing(2); lay.addWidget(self.t); lay.addWidget(self.v)

        self._cur = 0; self._target = int(value)
        self._timer = QtCore.QTimer(self); self._timer.timeout.connect(self._step)
        self.setValue(value)

        # cho phép click
        self.setCursor(QtCore.Qt.PointingHandCursor)

    # đăng ký callback click
    def set_on_click(self, cb):
        self._on_click = cb

    def mouseReleaseEvent(self, e: QtGui.QMouseEvent):
        if e.button() == QtCore.Qt.LeftButton and callable(self._on_click):
            self._on_click()
        return super().mouseReleaseEvent(e)

    def setValue(self, v:int):
        self._target = int(v); self._elapsed = 0; self._start = self._cur
        self._timer.start(16)

    def _step(self):
        self._elapsed += 16; dur = 680
        t = min(1.0, self._elapsed/dur); k = 1 - pow(1-t, 3)
        self._cur = int(self._start + (self._target - self._start) * k)
        self.v.setText(f"{self._cur:,}")
        if t >= 1.0: self._timer.stop()


class GradientButton(QtWidgets.QPushButton):
    def __init__(self, text="", a="#2563EB", b="#3B82F6"):
        super().__init__(text)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setStyleSheet(f"""
            GradientButton {{
                color:#fff;border:none;border-radius:12px;
                background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 {a},stop:1 {b});
                padding:8px 16px;font-weight:600;
            }}
            GradientButton:hover {{
                border:1px solid rgba(37,99,235,0.25);
            }}
            /* >>> thêm cảm giác NHẤN, giữ nguyên màu nền */
            GradientButton:pressed {{
                /* đẩy nội dung xuống 1px để có cảm giác đè */
                padding:9px 16px 7px 16px;
                /* bevel nhẹ: viền trên tối, viền dưới sáng để tạo chiều sâu */
                border:1px solid rgba(37,99,235,0.30);
                border-top-color: rgba(0,0,0,0.22);
                border-bottom-color: rgba(255,255,255,0.18);
                border-left-color: rgba(37,99,235,0.30);
                border-right-color: rgba(37,99,235,0.30);
            }}
            GradientButton:disabled {{
                background:#94A3B8;
                color:#E5E7EB;
                border:none;
            }}
        """)


class SoftButton(QtWidgets.QPushButton):
    def __init__(self, text="", primary=False):
        super().__init__(text)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setCheckable(False)
        self.setStyleSheet("""
            SoftButton {
                color:#0F172A;
                background:#FFFFFF;
                border:1px solid #CBD5E1;
                border-radius:12px;
                padding:8px 14px;
                font-weight:600;
            }
            SoftButton:hover { background:#F8FAFC; border-color:#94A3B8; }
            SoftButton:pressed { background:#F1F5F9; }
            SoftButton:disabled { color:#94A3B8; background:#F1F5F9; border-color:#E2E8F0; }
            SoftButton:checked { color:#1E40AF; background:#E6F0FF; border-color:#2563EB; }
            SoftButton:focus { outline: none; border-color:#2563EB; }
        """)
        
# ================= Force Dark Titlebar =================
def force_dark_titlebar(widget, enabled: bool = True) -> bool:
    """
    Ép thanh tiêu đề Windows về Dark bất kể theme hệ thống.
    Tries both attributes: 20 (Win10 1903+) rồi 19 (Win10 1809).
    """
    try:
        hwnd = int(widget.winId())
    except Exception:
        return False

    try:
        value = ctypes.c_int(1 if enabled else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            try:
                res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(hwnd),
                    ctypes.c_int(attr),
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
                if res == 0:
                    return True
            except Exception:
                # thử attr còn lại
                pass
    except Exception:
        pass
    return False
# ================= Donut Progress =================
class DonutProgress(QtWidgets.QWidget):
    def __init__(self, diameter=220, ring_thickness=16, hole_ratio=None, center_ratio=0.57, parent=None):
        super().__init__(parent)
        self._d = int(diameter)
        self._val = 0.0
        self._state = "idle"
        self._d = int(diameter)
        if hole_ratio is not None:
            hole_ratio = max(0.2, min(0.92, float(hole_ratio)))
            self._thick = int((self._d - (self._d * hole_ratio)) / 2)
        else:
            self._thick = int(ring_thickness)
        self.setFixedSize(self._d, self._d)
        self._track = QtGui.QColor("#EEF2F7")
        self._arc_work = QtGui.QColor("#0073FF")
        self._arc_ok   = QtGui.QColor("#16A34A")
        self._arc_err  = QtGui.QColor("#FF0000")
        self._center_ok  = QtGui.QColor("#16A34A")
        self._center_err = QtGui.QColor("#FF0000")
        self._thick = ring_thickness
        self._center_ratio = float(center_ratio)
        self._show_pct = False
        self._pct_font_delta = 5
        self._pct_y_bias = 0.12
        self._pct_color = QtGui.QColor("#0F172A")

    def setPercentVisible(self, show: bool):
        self._show_pct = bool(show); self.update()

    def setPercentFontDelta(self, delta: int):
        self._pct_font_delta = int(delta); self.update()

    def sizeHint(self):
        return QtCore.QSize(self._d, self._d)

    def setValue(self, v: float):
        v = max(0.0, min(100.0, float(v)))
        if abs(v - self._val) > 0.001:
            self._val = v; self.update()

    def value(self) -> float:
        return self._val

    def setState(self, s: str):
        s = s.lower()
        if s not in ("idle","working","ok","err"): s = "idle"
        if s != self._state:
            self._state = s; self.update()

    def state(self) -> str:
        return self._state

    def _arcColor(self) -> QtGui.QColor:
        return {
            "ok": self._arc_ok, "err": self._arc_err,
            "working": self._arc_work, "idle": QtGui.QColor("#E5E7EB"),
        }.get(self._state, self._arc_work)

    def _percentColor(self) -> QtGui.QColor:
        return {"ok": self._arc_ok, "err": self._arc_err, "working": self._arc_work}.get(self._state, QtGui.QColor("#64748B"))

    def _drawCheck(self, p: QtGui.QPainter, cx, cy, r):
        pen = QtGui.QPen(QtGui.QColor("#FFFFFF"), max(4, r*0.12), QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin)
        p.setPen(pen)
        a = QtCore.QPointF(cx - r*0.35, cy + r*0.05)
        b = QtCore.QPointF(cx - r*0.10, cy + r*0.30)
        c = QtCore.QPointF(cx + r*0.35, cy - r*0.25)
        p.drawLine(a, b); p.drawLine(b, c)

    def _drawCross(self, p: QtGui.QPainter, cx, cy, r):
        pen = QtGui.QPen(QtGui.QColor("#FFFFFF"), max(4, r*0.14), QtCore.Qt.SolidLine, QtCore.Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(cx - r*0.35, cy - r*0.35), QtCore.QPointF(cx + r*0.35, cy + r*0.35))
        p.drawLine(QtCore.QPointF(cx - r*0.35, cy + r*0.35), QtCore.QPointF(cx + r*0.35, cy - r*0.35))

    # NEW: Dấu ! ở giữa (idle: trắng, working: xanh như arc)
    def _drawDollar(self, p: QtGui.QPainter, cx, cy, r):
        txt = "!"

        # Chọn màu theo state
        col = QtGui.QColor("#FFFFFF")  # mặc định idle: trắng
        if self._state == "working":
            col = self._arc_work            # xanh cùng màu vòng processing

        # Font đậm, tự co size để vừa hình tròn giữa
        f = self.font()
        f.setBold(True)

        target_w = r * 1.55
        target_h = r * 1.55
        size = max(6.0, r * 1.8)
        for _ in range(20):
            f.setPointSizeF(size)
            fm = QtGui.QFontMetricsF(f)
            w = fm.horizontalAdvance(txt)
            h = fm.height()
            if w <= target_w and h <= target_h:
                break
            size *= 0.92

        p.setFont(f)
        p.setPen(QtGui.QPen(col))

        rect = QtCore.QRectF(cx - r, cy - r, 2*r, 2*r)
        p.drawText(rect, QtCore.Qt.AlignCenter, txt)


    def paintEvent(self, _):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = self.rect().adjusted(8, 8, -8, -8)
        cx, cy = rect.center().x(), rect.center().y()
        radius_outer = min(rect.width(), rect.height())/2.0

        penTrack = QtGui.QPen(self._track, self._thick, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap)
        p.setPen(penTrack); p.drawArc(rect, 0, 16*360)

        span = int(16 * 360 * (self._val/100.0))
        penArc = QtGui.QPen(self._arcColor(), self._thick, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap)
        p.setPen(penArc); p.drawArc(rect, 90*16, -span)

        r_hole = max(0.0, radius_outer - self._thick)
        r_center = max(2.0, r_hole * self._center_ratio)
        center_col = QtGui.QColor("#E5E7EB")
        if self._state == "ok": center_col = self._center_ok
        elif self._state == "err": center_col = self._center_err
        elif self._state == "working": center_col = QtGui.QColor("#E6F0FF")

        p.setBrush(center_col); p.setPen(QtCore.Qt.NoPen)
        p.drawEllipse(QtCore.QPointF(cx, cy), r_center, r_center)

        # state symbols
        if self._state == "ok":
            self._drawCheck(p, cx, cy, r_center)
        elif self._state == "err":
            self._drawCross(p, cx, cy, r_center)
        else:
            # NEW: idle & working → hiện dấu “!”
            self._drawDollar(p, cx, cy, r_center)
            
        if self._show_pct:
            radial_mid = (r_center + r_hole) * 0.5
            cy_txt = cy + (radial_mid - r_center * self._pct_y_bias)
            txt = f"{int(round(self._val))}%"
            fnt = self.font(); fnt.setBold(True); fnt.setPointSizeF(fnt.pointSizeF() + self._pct_font_delta)
            p.setFont(fnt); p.setPen(self._percentColor())
            fm = QtGui.QFontMetricsF(fnt); w = fm.horizontalAdvance(txt); h = fm.height()
            p.drawText(QtCore.QPointF(cx - w/2.0, cy_txt + h/3.2), txt)

# ================= Worker =================
class Worker(QtCore.QObject, QtCore.QRunnable):
    success = QtCore.Signal(object)
    failure = QtCore.Signal(str)
    def __init__(self, fn, *args, **kw):
        QtCore.QObject.__init__(self); QtCore.QRunnable.__init__(self)
        self.fn, self.args, self.kw = fn, args, kw
        self.setAutoDelete(True)
    def run(self):
        try:
            res = self.fn(*self.args, **self.kw); self.success.emit(res)
        except Exception as e:
            self.failure.emit(str(e))

# ================= Animate splitter ratio =================
class _SplitSizesAnimator(QtCore.QObject):
    rChanged = QtCore.Signal(float)
    def __init__(self, splitter: QtWidgets.QSplitter, right_widget: QtWidgets.QWidget, parent=None):
        super().__init__(parent)
        self.splitter = splitter
        self.right = right_widget
        self.anim = None

    def _apply(self, r):
        total = max(1, self.splitter.size().width())
        right = int(total * max(0.0, min(1.0, r)))
        left  = max(200, total - right)
        self.splitter.setSizes([left, right])

    def stop(self):
        if self.anim and self.anim.state() != QtCore.QAbstractAnimation.Stopped:
            self.anim.stop()
        self.anim = None

    def animate_to_ratio(self, r_target: float, duration=460, overshoot_px=28):
        self.stop()
        total = max(1, self.splitter.size().width())
        sizes = self.splitter.sizes()
        cur_r = (sizes[1] / total) if total else 0.0
        over = max(0.0, min(0.08, overshoot_px / total))
        r_over = max(0.0, min(1.0, r_target + over))
        seq = QtCore.QSequentialAnimationGroup(self)
        a1 = QtCore.QVariantAnimation(self)
        a1.setDuration(duration); a1.setStartValue(cur_r); a1.setEndValue(r_over)
        a1.setEasingCurve(QtCore.QEasingCurve.OutBack); a1.valueChanged.connect(self._apply)
        a2 = QtCore.QVariantAnimation(self)
        a2.setDuration(int(duration*0.4)); a2.setStartValue(r_over); a2.setEndValue(r_target)
        a2.setEasingCurve(QtCore.QEasingCurve.InOutCubic); a2.valueChanged.connect(self._apply)
        seq.addAnimation(a1); seq.addAnimation(a2)
        self.anim = seq; seq.start()

    def animate_hide(self, duration=360):
        self.stop()
        total = max(1, self.splitter.size().width())
        sizes = self.splitter.sizes()
        cur_r = (sizes[1] / total) if total else 0.0
        a = QtCore.QVariantAnimation(self)
        a.setDuration(duration); a.setStartValue(cur_r); a.setEndValue(0.0)
        a.setEasingCurve(QtCore.QEasingCurve.InBack); a.valueChanged.connect(self._apply)
        self.anim = a; a.start()

# ================= Persist installed state via QSettings =================
_ORG = "ALVN"
_APP = "SelfServiceAgent"
_KEY_LIST = "installed_ids"
_KEY_GROUP = "installed"

def _load_installed_state() -> set:
    s = QtCore.QSettings(_ORG, _APP)
    ids = set()
    lst = s.value(_KEY_LIST, [], type=list)
    if isinstance(lst, str):
        lst = [x for x in lst.split(",") if x]
    ids |= set(map(str, lst))
    s.beginGroup(_KEY_GROUP)
    try:
        for k in s.childKeys():
            val = s.value(k, False)
            ok = val if isinstance(val, bool) else str(val).strip().lower() in ("true","1","yes")
            if ok: ids.add(str(k))
    finally:
        s.endGroup()
    return ids

def _save_installed_state(ids: set):
    s = QtCore.QSettings(_ORG, _APP)
    s.setValue(_KEY_LIST, list(sorted(ids)))
    s.beginGroup(_KEY_GROUP)
    try:
        for k in s.childKeys(): s.remove(k)
        for sid in sorted(ids): s.setValue(sid, True)
    finally:
        s.endGroup()
    s.sync()

# ===== NEW: Persist row status (idle|ok|err) =====
_KEY_STATUS = "status"

def _load_status_state() -> dict:
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_STATUS)
    out = {}
    try:
        for k in s.childKeys():
            out[str(k)] = str(s.value(k, "idle")).lower()
    finally:
        s.endGroup()
    return out

def _save_status_state(st_map: dict):
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_STATUS)
    try:
        for k in s.childKeys(): s.remove(k)
        for sid, st in st_map.items():
            s.setValue(str(sid), str(st))
    finally:
        s.endGroup()
    s.sync()

# ===== NEW: Persist last action text per ID (e.g. "Install", "Install Failed")
_KEY_STATUS_ACTION = "status_action"

def _load_status_action() -> dict:
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_STATUS_ACTION)
    out = {}
    try:
        for k in s.childKeys():
            out[str(k)] = str(s.value(k, ""))
    finally:
        s.endGroup()
    return out

def _save_status_action(act_map: dict):
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_STATUS_ACTION)
    try:
        for k in s.childKeys(): s.remove(k)
        for sid, txt in act_map.items():
            s.setValue(str(sid), str(txt))
    finally:
        s.endGroup()
    s.sync()

# ===== NEW: Persist installed version per ID =====
_KEY_INST_VER = "installed_ver"

def _load_installed_versions() -> dict:
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_INST_VER)
    out = {}
    try:
        for k in s.childKeys():
            out[str(k)] = str(s.value(k, ""))
    finally:
        s.endGroup()
    return out

def _save_installed_versions(vmap: dict):
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_INST_VER)
    try:
        for k in s.childKeys(): s.remove(k)
        for sid, ver in vmap.items():
            s.setValue(str(sid), str(ver))
    finally:
        s.endGroup()
    s.sync()

# ===== NEW: Persist per-ID timestamps (install_ok, reinstall_ok, uninstall_ok, update_available) =====
_KEY_TS = "times"
_TS_KEYS = (
    "install_ok", "reinstall_ok", "uninstall_ok", "update_available",
    "install_fail", "reinstall_fail", "uninstall_fail"
)


def _load_time_state() -> dict:
    s = QtCore.QSettings(_ORG, _APP)
    out = {}
    s.beginGroup(_KEY_TS)
    try:
        for sid in s.childGroups():
            s.beginGroup(sid)
            try:
                out[sid] = {k: str(s.value(k, "")) for k in _TS_KEYS}
            finally:
                s.endGroup()
    finally:
        s.endGroup()
    return out

def _save_time_state(tsmap: dict):
    s = QtCore.QSettings(_ORG, _APP)
    s.beginGroup(_KEY_TS)
    try:
        # không xoá toàn bộ group để tránh flash; ghi từng sid
        for sid, d in tsmap.items():
            s.beginGroup(sid)
            try:
                for k in _TS_KEYS:
                    v = d.get(k, "")
                    if v: s.setValue(k, v)
                    else:
                        # remove key nếu rỗng
                        if k in s.childKeys(): s.remove(k)
            finally:
                s.endGroup()
    finally:
        s.endGroup()
    s.sync()

class MenuAgentViewer(QtWidgets.QDialog):
    """Viewer full-khung cho PDF/HTML/MD/ảnh bằng QWebEngineView (inline)."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MenuAgent Viewer")
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Window)
        self.show()  # cần re-show để flags có hiệu lực đầy đủ
        QtCore.QTimer.singleShot(0, lambda: force_dark_titlebar(self, True))
        self.resize(1100, 760)
        wrap = QtWidgets.QVBoxLayout(self); wrap.setContentsMargins(8,8,8,8); wrap.setSpacing(8)
       
        # topbar
        top = QtWidgets.QHBoxLayout()
        self.lbl = QtWidgets.QLabel("—"); self.lbl.setObjectName("muted")
        top.addWidget(self.lbl)
        top.addStretch(1)
        self.btnBack = GradientButton("Đóng", "#0EA5E9", "#22D3EE")
        self.btnBack.clicked.connect(self.accept)
        top.addWidget(self.btnBack)
        wrap.addLayout(top)

        # web view
        _ensure_webengine()
        self.web = QWebEngineView(self)
        # tắt cache để tránh dính nội dung cũ
        prof = self.web.page().profile()
        prof.setHttpCacheType(QWebEngineProfile.NoCache)
        prof.setHttpCacheMaximumSize(0)
        prof.clearHttpCache()

        # BẬT plugin/PDF viewer TRÊN INSTANCE (không dùng defaultSettings)
        s = self.web.settings()
        s.setAttribute(QWebEngineSettings.PluginsEnabled, True)
        # Một số bản PySide6 không có PdfViewerEnabled -> kiểm tra trước khi set
        if hasattr(QWebEngineSettings, 'PdfViewerEnabled'):
            s.setAttribute(QWebEngineSettings.PdfViewerEnabled, True)

        wrap.addWidget(self.web, 1)

    def open_url(self, url: str, title: str):
        self.lbl.setText(title)
        # xoá trắng trước để WebEngine không reuse trang cũ
        self.web.setUrl(QtCore.QUrl("about:blank"))
        QtCore.QTimer.singleShot(0, lambda: self.web.load(QtCore.QUrl(url)))
        self.show()


# ================= MainWindow =================
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SelfService Agent — {HOSTNAME}")
        # Tỉ lệ mong muốn theo vùng màn hình khả dụng (bỏ qua taskbar)
        self._ratio_w = 0.8083   # ~70.83%
        self._ratio_h = 0.9293   # ~75.93%

        # Cấm phóng to/thu nhỏ và resize
        self.setWindowFlag(QtCore.Qt.WindowMaximizeButtonHint, False)
        self.setWindowFlag(QtCore.Qt.WindowMinimizeButtonHint, True)

        # Tính kích thước theo % của availableGeometry và căn giữa
        self._apply_ratio_geometry()

        # === Responsive scaling cho khung Tiến trình (<1366x786) ===
        scr = self.screen() or QtWidgets.QApplication.primaryScreen()
        ag  = scr.availableGeometry()
        self._ui_scale = 0.5 if (ag.width() < 1366 or ag.height() < 786) else 1.0

        self.pool = QtCore.QThreadPool.globalInstance()
        self._workers = []
        self._softs, self._filtered, self._current = [], [], None
        # --- Anti-spam cho Refresh & toast ---
        self._refreshing = False
        self._last_refresh_click = 0.0
        self._aggregate_msgs = []       # gom thông báo trong lúc refresh
        self._last_toast_at = 0.0       # rate-limit toast
        self._last_toast_msg = ""       # chống lặp cùng message

        self._detailVisible = False
        self._animGroup = None
        self._actionStartTs = None
        self._progressTimer = QtCore.QTimer(self); self._progressTimer.setInterval(120)
        self._progressTimer.timeout.connect(self._tick_progress)
        self._heartbeatTimer = QtCore.QTimer(self); self._heartbeatTimer.setInterval(2000)
        self._heartbeatTimer.timeout.connect(self._heartbeat_log)
        self._running = False
        self._pending_action = None

        self._installed = _load_installed_state()
        self._status_action_by_id = _load_status_action()   # sid -> "Install" / "Install Failed" / ...
        self._status_by_id = _load_status_state()           # sid -> idle|ok|err  (BẮT BUỘC CÓ)

        # NEW:
        self._installed_versions = _load_installed_versions()  # sid -> version đã cài
        self._ts_by_id = _load_time_state()                    # sid -> {install_ok, ...}

        # --- Sidebar state (PHẢI có trước load_menuagent) ---
        self._sb_collapsed = True      # mặc định thu gọn
        self._menu_buttons = []        # danh sách các QToolButton của sidebar
        self.sidebar = None            # QWidget của sidebar
        self._sb_anim = None           # giữ ref animation để khỏi bị GC
        # --- end Sidebar state ---

        self._build_ui()
        self._apply_qss()
        self.installEventFilter(self)          # theo dõi sự kiện layout/resize
        self._kill_hscroll_globally()          # chạy 1 lần sau khi build UI
        self._init_top_banner()

        # Ẩn toàn bộ dòng lịch sử của card ngay khi mở app
        self._refresh_history_labels("")

        # self.load_catalog()              # HOÃN: gọi sau khi show()
        #self._build_inline_view()          # nếu viewer nặng, bạn cũng có thể hoãn luôn (tùy)
        # self.load_menuagent()            # HOÃN: gọi sau khi show()

        self._first_show_done = False      # cờ để chỉ chạy defer 1 lần sau khi show
        self._splitPush = _SplitSizesAnimator(self.split, self.detailPanel, self)
        self._row_by_id = {}

        # NEW: cờ để biết install hiện tại có phải reinstall không
        self._is_reinstall = False
        self._action_sid = None
        # --- Network monitor ---
        self._net_online = None
        self._net_warned = False
        self._probe_fail_count = 0         # NEW: số lần FAIL liên tiếp
        self._probe_ok_count = 0           # NEW: số lần OK liên tiếp
        self._probe_busy = False           # NEW: chặn probe chồng nhau
        self._offlineBox = None            # popup lỗi mạng (non-modal)

        self._netMonTimer = QtCore.QTimer(self)
        self._netMonTimer.setInterval(7000)   # was 3000 → 7s/lần để giảm false alarm
        self._netMonTimer.timeout.connect(self._probe_network_async)
        self._netMonTimer.start()


        # --- progress snapshot cho app đang chạy ---
        self._last_progress_value = 0.0   # phần trăm gần nhất (0..100)
        self._last_progress_state = "idle"  # idle|working|ok|err

    def _apply_ratio_geometry(self):
        # Lấy đúng màn hình chứa cửa sổ (nếu chưa có, fallback về primary)
        scr = self.screen() or QtWidgets.QApplication.primaryScreen()
        ag  = scr.availableGeometry()  # bỏ qua taskbar/đế dock

        w = int(round(ag.width()  * float(getattr(self, "_ratio_w", 0.7083))))
        h = int(round(ag.height() * float(getattr(self, "_ratio_h", 0.7593))))

        x = ag.x() + (ag.width()  - w) // 2
        y = ag.y() + (ag.height() - h) // 2

        # Đặt hình học và khóa kích thước để không thể resize/max/min
        self.setGeometry(x, y, w, h)
        self.setFixedSize(w, h)

    def _auto_adjust_layout_by_width(self):
        w = self.width()
        try:
            if w < 1000:
                self._set_sidebar_expanded(False)  # ưu tiên nội dung
            elif w >= 1200:
                self._set_sidebar_expanded(True)   # đủ rộng thì mở
        except Exception:
            pass

    def resizeEvent(self, e: QtGui.QResizeEvent) -> None:
        super().resizeEvent(e)
        # Cửa sổ bị khóa kích thước nên chủ yếu chạy khi khởi tạo/lần đầu show,
        # nhưng vẫn an toàn nếu sau này bạn thay đổi policy.
        self._auto_adjust_layout_by_width()

    def eventFilter(self, obj, ev):
        if obj is self and ev.type() in (
            QtCore.QEvent.Type.Show,
            QtCore.QEvent.Type.LayoutRequest,
            QtCore.QEvent.Type.Resize
        ):
            # Đợi 1 nhịp cho layout ổn rồi mới kill h-scroll (tránh giật)
            QtCore.QTimer.singleShot(0, self._kill_hscroll_globally)
        return super().eventFilter(obj, ev)

    def _kill_hscroll_globally(self):
        # 1) Mọi QAbstractScrollArea: tắt H-scrollbar
        for w in self.findChildren(QtWidgets.QAbstractScrollArea):
            try:
                w.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            except Exception:
                pass

        # 2) Với QScrollArea: đảm bảo nội dung co giãn theo chiều ngang
        for sa in self.findChildren(QtWidgets.QScrollArea):
            try:
                sa.setWidgetResizable(True)
            except Exception:
                pass

        # 3) Với QListView/QListWidget: bật wrapping & auto adjust
        for lv in self.findChildren(QtWidgets.QListView):
            try:
                lv.setWrapping(True)
                lv.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
                # Nếu là danh sách text dài: elide + word wrap để khỏi tràn ngang
                if hasattr(lv, "setWordWrap"):
                    lv.setWordWrap(True)
            except Exception:
                pass

        # 4) Với QTableView: căng cột để không cần H-scroll
        for tv in self.findChildren(QtWidgets.QTableView):
            try:
                # BỎ QUA bảng chính (self.table) để không phá cấu hình từng cột
                if tv is getattr(self, "table", None):
                    continue
                h = tv.horizontalHeader()
                h.setStretchLastSection(True)
                # Không đụng SectionResizeMode toàn bảng của tv là self.table
                h.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            except Exception:
                pass


    def _is_viewing_action(self) -> bool:
        """Đang hiển thị đúng app đang chạy?"""
        try:
            return bool(self._action_sid and self._current and str(self._current.get("id","")) == self._action_sid)
        except Exception:
            return False

    def _show_default_progress_view_for_non_running(self):
        """Dùng khi xem B trong lúc A đang chạy: chỉ set UI về mặc định, KHÔNG đụng timer."""
        self.donut.setState("idle")
        self.donut.setValue(0)
        self.donut.setPercentVisible(False)
        self.lblPercentBig.setText("")
        base = self.font().pointSizeF()
        idle_color = self._state_color("idle")
        self.secTitle.setText("Tiến trình")
        self.secTitle.setStyleSheet(f"background:transparent; font-size:{base+3:.1f}pt; font-weight:700; color:{idle_color}; margin-bottom:25px; margin-top:15px;")
        self.lblLine1.setText("Chưa có tiến trình")
        self.lblLine2.setText("Click Install hoặc Uninstall để bắt đầu tiến trình")
        self.lblLine3.setText("")
        self._apply_status_emphasis(self.lblLine1)
        self._apply_status_emphasis(self.lblLine2)
        self._apply_status_emphasis(self.lblLine3)

    def _sync_progress_view(self):
        """Khi quay lại đúng app đang chạy: dựng lại UI theo snapshot gần nhất."""
        self.donut.setState(self._last_progress_state)
        self.donut.setValue(self._last_progress_value)
        self.donut.setPercentVisible(True if self._last_progress_state in ("working","ok") else False)
        self._refresh_progress_title_style()
        # Giữ nguyên text hiện có (đã set khi bắt đầu action); chỉ cập nhật nhấn mạnh màu theo state
        self._apply_status_emphasis(self.lblLine1)
        self._apply_status_emphasis(self.lblLine2)
        self._apply_status_emphasis(self.lblLine3)

    # ---------- UI ----------
    def _build_ui(self):
        bg = QtWidgets.QWidget(); self.setCentralWidget(bg)
        H = QtWidgets.QHBoxLayout(bg); H.setContentsMargins(0,0,0,0); H.setSpacing(0)

        # Sidebar
        self._SB_COLLAPSED_W = 60   # <<< BỀ NGANG MENU KHI CHƯA HOVER (mặc định bạn đang 56)
        self._SB_EXPANDED_W  = 228  # bề ngang khi hover/mở rộng (giữ giá trị bạn đang dùng)
        side = QtWidgets.QFrame(); side.setObjectName("sidebar")
        side.setFrameShape(QtWidgets.QFrame.NoFrame)                  # THÊM: bỏ khung của QFrame
        sv = QtWidgets.QVBoxLayout(side); sv.setContentsMargins(10,14,10,14); sv.setSpacing(12)

        # Collapsible
        self.sidebar = side
        side.setFixedWidth(self._SB_COLLAPSED_W)
        side.setMaximumWidth(self._SB_COLLAPSED_W)

        # Hover expand/collapse (giữ nguyên)
        self._sb_hover_timer = QtCore.QTimer(self)
        self._sb_hover_timer.setSingleShot(True)
        self.sidebar.enterEvent = self._on_sidebar_enter
        self.sidebar.leaveEvent = self._on_sidebar_leave
        
        # KẾT NỐI 1 LẦN – KHÔNG dùng disconnect() và KHÔNG dùng lambda ẩn danh
        try:
            self._sb_hover_timer.timeout.connect(self._on_sb_hover_timeout, QtCore.Qt.UniqueConnection)
        except TypeError:
            # fallback nếu Qt build không hỗ trợ UniqueConnection
            if not getattr(self, "_sb_hover_connected", False):
                self._sb_hover_timer.timeout.connect(self._on_sb_hover_timeout)
                self._sb_hover_connected = True
                
        # Menu list trong ScrollArea
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("sidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)                # THÊM: bỏ viền của QScrollArea
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)   # THÊM: ẩn thanh cuộn ngang
        scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)      # THÊM: chỉ cuộn dọc khi cần
        sv.addWidget(scroll, 1)

        vp = scroll.viewport()
        vp.setObjectName("sidebarViewport")                          # THÊM
        vp.setAttribute(QtCore.Qt.WA_StyledBackground, True)         # THÊM
        vp.setStyleSheet("background:#F1F5F9;") 
        
        holder = QtWidgets.QWidget()
        holder.setObjectName("sidebarHolder")                        # << THÊM
        holder.setAttribute(QtCore.Qt.WA_StyledBackground, True)     # << THÊM để QSS bắt nền
        holder.setStyleSheet("background:transparent;")          # << THÊM để QSS bắt nền 
        scroll.setWidget(holder)
        self._menu_side_layout = QtWidgets.QVBoxLayout(holder)
        self._menu_side_layout.setContentsMargins(6,8,6,8)
        self._menu_side_layout.setSpacing(14)
        self._menu_side_layout.addStretch(1)
        sv.setSpacing(16)
        sv.addStretch()
        H.addWidget(side, 0)

        # Main area (giữ nguyên phần còn lại)
        canvas = QtWidgets.QWidget(); self._canvas = canvas
        H2 = QtWidgets.QVBoxLayout(canvas); H2.setContentsMargins(20,20,20,20); H2.setSpacing(14)
        H.addWidget(canvas, 1)

        # Topbar
        top = GlassCard()
        self.topbarCard = top 
        tl = QtWidgets.QHBoxLayout(top); tl.setContentsMargins(14,10,14,10)
        title = GradientTitleLabel("Software Center", self)
        title.setObjectName("appTitle")
        f = QtGui.QFont("Segoe UI", 26, QtGui.QFont.Weight.Black)
        f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 98)  # nhẹ -2%
        title.setFont(f)
        title.setGradient("#6366F1", "#06B6D4")  # Indigo → Cyan

        self.search = QtWidgets.QLineEdit(); self.search.setPlaceholderText("Tìm phần mềm…")
        self.search.textChanged.connect(self.apply_filter)
        self.btnRefresh = GradientButton("Làm mới", "#0EA5E9", "#22D3EE")
        self.btnRefresh.setObjectName("btnRefresh")
        self.btnRefresh.clicked.connect(self._refresh_all)
        tl.addWidget(title); tl.addStretch(); tl.addWidget(self.search, 2); tl.addWidget(self.btnRefresh)

        H2.addWidget(top)

        # KPI row
        row = QtWidgets.QHBoxLayout(); row.setSpacing(14)

        # 1) giữ nguyên Total
        self.k1 = StatCard("TOTAL SOFTWARES")

        # 2) Installed
        self.k2 = StatCard("INSTALLED SOFTWARE", "#10B981", "#34D399")

        # 3) Failed
        self.k3 = StatCard("FAILED SOFTWARE", "#F97316", "#FB7185")

        # 4) Update available
        self.k4 = StatCard("UPDATE AVAILABLE", "#0EA5E9", "#60A5FA")

        for k in (self.k1, self.k2, self.k3, self.k4):
            row.addWidget(k)

        # bộ lọc theo KPI (mặc định xem tất cả)
        self._kpi_mode = "all"
        self.k1.set_on_click(lambda: self._kpi_filter("all"))
        self.k2.set_on_click(lambda: self._kpi_filter("installed"))
        self.k3.set_on_click(lambda: self._kpi_filter("failed"))
        self.k4.set_on_click(lambda: self._kpi_filter("update"))

        H2.addLayout(row)

        # Splitter: table | detail
        self.split = QtWidgets.QSplitter(); self.split.setHandleWidth(10)
        self.split.splitterMoved.connect(self._on_splitter_moved)

        # Left (table)
        tbl = GlassCard()
        tv = QtWidgets.QVBoxLayout(tbl); tv.setContentsMargins(14,14,14,14)
        self.table = QtWidgets.QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(["Tên","Version","ID","Mô tả","Status"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)      # Version: cố định
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.Fixed)      # ID: cố định
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QtWidgets.QHeaderView.Interactive)

        # Cho phép cột nhỏ hơn (đừng khóa ở 120)
        hh.setMinimumSectionSize(50)

        # ĐẶT bề rộng mong muốn (đổi 50/100 tuỳ bạn)
        self.table.setColumnWidth(0, 280)
        self.table.setColumnWidth(1, 120)  # Version
        self.table.setColumnWidth(2, 120)  # ID
        # Status: mặc định rộng, sẽ tự co/giãn theo chip
        self._status_w_wide = 220
        self._status_w_compact = 75
        self.table.setColumnWidth(4, self._status_w_wide)

        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self.on_select)
        self.table.viewport().installEventFilter(self)
        tv.addWidget(self.table)
        self.split.addWidget(tbl)

        # Hàng đủ cao cho icon + chữ ở mọi scale (100–150%)
        vh = self.table.verticalHeader()
        fm = self.table.fontMetrics()
        row_h = max(44, int(fm.height() * 2.0))   # ~44px ở 100%, nhân theo font thực tế
        vh.setDefaultSectionSize(row_h)
        vh.setMinimumSectionSize(row_h)


        # Right (detail)
        detail = GlassCard(); self.detailPanel = detail
        dv = QtWidgets.QVBoxLayout(detail); dv.setContentsMargins(16,16,16,16); dv.setSpacing(10)

        hdr = QtWidgets.QHBoxLayout()
        self.detailTitle = QtWidgets.QLabel("Chưa chọn"); self.detailTitle.setObjectName("detailTitle")
        self.detailTitle.setAttribute(QtCore.Qt.WA_StyledBackground, True)      # << thêm
        self.detailTitle.setAutoFillBackground(False)                            # << thêm
        self.detailTitle.setStyleSheet("background: transparent;")               # << thêm
        self.detailSub   = QtWidgets.QLabel(""); self.detailSub.setObjectName("muted")
        self.detailSub.setAttribute(QtCore.Qt.WA_StyledBackground, True)         # << thêm
        self.detailSub.setAutoFillBackground(False)                               # << thêm
        self.detailSub.setStyleSheet("background: transparent;")                  # << thêm
        headTxt = QtWidgets.QVBoxLayout(); headTxt.addWidget(self.detailTitle); headTxt.addWidget(self.detailSub)
        self.btnCollapse = QtWidgets.QToolButton(); self.btnCollapse.setText("⮞"); self.btnCollapse.setToolTip("Thu gọn panel")
        self.btnCollapse.clicked.connect(lambda: self._hide_detail(lock=True))
        hdr.addLayout(headTxt); hdr.addStretch(); hdr.addWidget(self.btnCollapse)
        dv.addLayout(hdr)

        actions = QtWidgets.QHBoxLayout()
        self.btnInstall = GradientButton("Install", "#10B981", "#34D399")
        self.btnUninst  = GradientButton("Uninstall", "#EF4444", "#F97316")
        self.btnInstall.clicked.connect(lambda: self.run_action("install"))
        self.btnUninst.clicked.connect(lambda: self.run_action("uninstall"))
        actions.addWidget(self.btnInstall); actions.addWidget(self.btnUninst); actions.addStretch()
        dv.addLayout(actions)


        # ===== NEW: History card (timestamps) =====
        self.histCard = GlassCard()                 # giữ reference để ẩn/hiện card
        hist = self.histCard

        hl = QtWidgets.QGridLayout(hist)
        hl.setContentsMargins(0, 0, 0, 0)           # bỏ hết margin để khỏi cộng dồn
        hl.setHorizontalSpacing(8)
        hl.setVerticalSpacing(5)                    # mỗi dòng cách nhau đúng 5px

        def _lab(txt, muted=False):
            L = QtWidgets.QLabel(txt)
            if muted: L.setObjectName("muted")
            return L

        # --- KEY labels (cột trái)
        self.tsInstallOkKey     = _lab("Cài đặt thành công:", True)        # 1
        self.tsReinstallOkKey   = _lab("Reinstall thành công:", True)      # 2
        self.tsUninstallOkKey   = _lab("Gỡ cài đặt thành công:", True)     # 3
        self.tsUpdateAvailKey   = _lab("Cập nhật:", True)           # 4
        self.tsInstallFailKey   = _lab("Install thất bại:", True)          # 5
        self.tsReinstallFailKey = _lab("ReInstall thất bại:", True)        # 6
        self.tsUninstallFailKey = _lab("Uninstall thất bại:", True)        # 7

        # đặt vào lưới theo thứ tự 1..7
        hl.addWidget(self.tsInstallOkKey,     0, 0)
        hl.addWidget(self.tsReinstallOkKey,   1, 0)
        hl.addWidget(self.tsUninstallOkKey,   2, 0)
        hl.addWidget(self.tsUpdateAvailKey,   3, 0)
        hl.addWidget(self.tsInstallFailKey,   4, 0)
        hl.addWidget(self.tsReinstallFailKey, 5, 0)
        hl.addWidget(self.tsUninstallFailKey, 6, 0)

        # --- VALUE labels (cột phải)
        self.tsInstallOk     = QtWidgets.QLabel("")   # 1
        self.tsReinstallOk   = QtWidgets.QLabel("")   # 2
        self.tsUninstallOk   = QtWidgets.QLabel("")   # 3
        self.tsUpdateAvail   = QtWidgets.QLabel("")   # 4
        self.tsInstallFail   = QtWidgets.QLabel("")   # 5
        self.tsReinstallFail = QtWidgets.QLabel("")   # 6
        self.tsUninstallFail = QtWidgets.QLabel("")   # 7

        for v in (
            self.tsInstallOk, self.tsReinstallOk, self.tsUninstallOk,
            self.tsUpdateAvail, self.tsInstallFail, self.tsReinstallFail, self.tsUninstallFail
        ):
            v.hide()
            v.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        for k in (
            self.tsInstallOkKey, self.tsReinstallOkKey, self.tsUninstallOkKey,
            self.tsUpdateAvailKey, self.tsInstallFailKey, self.tsReinstallFailKey, self.tsUninstallFailKey
        ):
            spk = k.sizePolicy(); spk.setVerticalPolicy(QtWidgets.QSizePolicy.Fixed); k.setSizePolicy(spk)

        # đặt value vào lưới theo đúng hàng
        hl.addWidget(self.tsInstallOk,     0, 1)
        hl.addWidget(self.tsReinstallOk,   1, 1)
        hl.addWidget(self.tsUninstallOk,   2, 1)
        hl.addWidget(self.tsUpdateAvail,   3, 1)
        hl.addWidget(self.tsInstallFail,   4, 1)
        hl.addWidget(self.tsReinstallFail, 5, 1)
        hl.addWidget(self.tsUninstallFail, 6, 1)

        # căn dọc đẹp + role
        for w in (
            self.tsInstallOkKey, self.tsReinstallOkKey, self.tsUninstallOkKey,
            self.tsUpdateAvailKey, self.tsInstallFailKey, self.tsReinstallFailKey, self.tsUninstallFailKey,
            self.tsInstallOk, self.tsReinstallOk, self.tsUninstallOk,
            self.tsUpdateAvail, self.tsInstallFail, self.tsReinstallFail, self.tsUninstallFail
        ):
            w.setAlignment(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)

        for k in (
            self.tsInstallOkKey, self.tsReinstallOkKey, self.tsUninstallOkKey,
            self.tsUpdateAvailKey, self.tsInstallFailKey, self.tsReinstallFailKey, self.tsUninstallFailKey
        ):
            k.setProperty("role", "histKey")
        for v in (
            self.tsInstallOk, self.tsReinstallOk, self.tsUninstallOk,
            self.tsUpdateAvail, self.tsInstallFail, self.tsReinstallFail, self.tsUninstallFail
        ):
            v.setProperty("role", "histValue")

        dv.addWidget(hist)
        self.histCard.hide()

        # ====== KẾT QUẢ (Tiến trình 2 cột) ======
        resultCard = GlassCard()
        rc = QtWidgets.QVBoxLayout(resultCard); rc.setContentsMargins(14,14,14,14); rc.setSpacing(14)
        self._progress_rc = rc

        rowMain = QtWidgets.QHBoxLayout()
        rowMain.setSpacing(12)
        rowMain.setAlignment(QtCore.Qt.AlignTop)
        rc.addLayout(rowMain)
        self._progress_row = rowMain

        leftWrap = QtWidgets.QWidget(resultCard)
        leftWrap.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        leftWrap.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        left = QtWidgets.QVBoxLayout(leftWrap)
        left.setContentsMargins(0, 0, 24, 0)
        left.setSpacing(4)
        left.setAlignment(QtCore.Qt.AlignTop)
        self._progress_left = left

        self.secTitle = QtWidgets.QLabel("Tiến trình........", leftWrap)
        self.secTitle.setObjectName("progressTitle")
        self.secTitle.setAlignment(QtCore.Qt.AlignLeft)
        self.secTitle.setMargin(0); self.secTitle.setIndent(0)

        self.lblLine1 = QtWidgets.QLabel("", leftWrap)
        self.lblLine2 = QtWidgets.QLabel("", leftWrap)
        self.lblLine3 = QtWidgets.QLabel("", leftWrap)

        self.secTitle.setAlignment(QtCore.Qt.AlignLeft)
        self.secTitle.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)

        for lab in (self.lblLine1, self.lblLine2, self.lblLine3):
            lab.setObjectName("progressText")
            lab.setWordWrap(True)
            lab.setMargin(0)
            lab.setIndent(0)
            pol = lab.sizePolicy()
            pol.setHeightForWidth(True)
            lab.setSizePolicy(pol)

        left.addWidget(self.secTitle)
        left.addWidget(self.lblLine1)
        left.addWidget(self.lblLine2)
        left.addWidget(self.lblLine3)
        

        self._init_progress_fonts()

        right = QtWidgets.QVBoxLayout()
        right.setSpacing(8)
        right.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
        self._progress_right = right

        d = int(240 * getattr(self, "_ui_scale", 1.0))
        self.donut = DonutProgress(diameter=d, hole_ratio=0.4, parent=resultCard)

        right.addWidget(self.donut, alignment=QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter)

        self.lblPercentBig = QtWidgets.QLabel("")
        fp = self.lblPercentBig.font(); fp.setBold(True); fp.setPointSizeF(fp.pointSizeF() + 8)
        self.lblPercentBig.setFont(fp)
        self.lblPercentBig.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter)
        self.lblPercentBig.setFixedWidth(self.donut.sizeHint().width())
        self.lblPercentBig.setStyleSheet("color:#0F172A; margin-top:6px;")
        right.addWidget(self.lblPercentBig)
        self.lblPercentBig.hide()

        rowMain.addWidget(leftWrap)
        rowMain.addLayout(right)
        rowMain.setStretch(0, 1)
        rowMain.setStretch(1, 0)

        # Tools (Xem chi tiết / Clear)
        toolsWrap = QtWidgets.QWidget(resultCard)
        toolsWrap.setSizePolicy(QtWidgets.QSizePolicy.Minimum, QtWidgets.QSizePolicy.Fixed)
        tw = QtWidgets.QHBoxLayout(toolsWrap)
        tw.setContentsMargins(0, 0, 0, 0); tw.setSpacing(10); tw.addStretch()
        self._progress_tools_layout = tw

        self.btnToggleLog = SoftButton("Xem chi tiết")
        self.btnToggleLog.setCheckable(True)
        self.btnToggleLog.toggled.connect(self._toggle_log_overlay)
        tw.addWidget(self.btnToggleLog)

        self._btnClearMain = btnClear = SoftButton("Clear"); btnClear.clicked.connect(self._clear_log)

        tw.addWidget(btnClear)
        rc.addWidget(toolsWrap, 0, QtCore.Qt.AlignRight)

        # Log overlay
        self._resultCard = resultCard
        self._logOverlay = QtWidgets.QFrame(resultCard)
        self._logOverlay.setObjectName("logOverlay")
        self._logOverlay.setStyleSheet("""
            #logOverlay {
                background: rgba(255,255,255, 240);
                border: 1px solid #E5E7EB;
                border-radius: 12px;
            }
        """)
        self._logOverlay.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, False)
        self._logOverlay.raise_()
        self._logOverlay.hide()

        self._overlay_layout = ol = QtWidgets.QVBoxLayout(self._logOverlay)
        ol.setContentsMargins(12, 12, 12, 12); ol.setSpacing(10)


        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMinimumHeight(160)

        hdr = QtWidgets.QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0); hdr.setSpacing(10); hdr.addStretch()
        self._btnHideOverlay = btnHideOverlay = SoftButton("Ẩn chi tiết"); btnHideOverlay.setToolTip("Đóng khung log (Esc)")

        btnHideOverlay.clicked.connect(lambda: self.btnToggleLog.setChecked(False))
        hdr.addWidget(btnHideOverlay)
        self._btnClearOverlay = btnClearOverlay = SoftButton("Clear"); btnClearOverlay.setToolTip("Xoá log")

        btnClearOverlay.clicked.connect(self._clear_log)
        hdr.addWidget(btnClearOverlay)
        ol.addLayout(hdr)

        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMinimumHeight(160)
        ol.addWidget(self.log)

        self._resultCard.installEventFilter(self)
        dv.addWidget(resultCard)
        # Áp dụng co nhỏ 1/2 cho toàn bộ khung Tiến trình nếu cần
        self._apply_progress_scale()

        self.split.addWidget(detail)
        H2.addWidget(self.split, 1)

        self._logEsc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Escape), self._logOverlay)
        self._logEsc.activated.connect(lambda: self.btnToggleLog.setChecked(False))

        QtCore.QTimer.singleShot(0, self._collapse_to_zero_initial)

        # Status
        statusCard = GlassCard()
        self.statusCard = statusCard
        sbtm = QtWidgets.QHBoxLayout(statusCard); sbtm.setContentsMargins(14,8,14,8)
        self.status = QtWidgets.QLabel("Sẵn sàng"); self.status.setObjectName("muted")
        # >>> BỔ SUNG 3 DÒNG NÀY để bỏ nền xanh nhạt <<<
        self.status.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.status.setAutoFillBackground(False)
        self.status.setStyleSheet("background: transparent;")
        self.spinner = QtWidgets.QProgressBar(); self.spinner.setRange(0,0); self.spinner.setVisible(False); self.spinner.setFixedWidth(200)
        sbtm.addWidget(self.status); sbtm.addStretch(); sbtm.addWidget(self.spinner)
        H2.addWidget(statusCard)

        # Fade-in
        op = QtWidgets.QGraphicsOpacityEffect(canvas); canvas.setGraphicsEffect(op)
        fade = QtCore.QPropertyAnimation(op, b"opacity", self); fade.setDuration(320)
        fade.setStartValue(0.0); fade.setEndValue(1.0); fade.start()

    def _init_top_banner(self):
        """Khởi tạo banner thông báo trên đỉnh cửa sổ."""
        b = QtWidgets.QFrame(self)
        b.setObjectName("topBanner")
        b.setStyleSheet(
            "#topBanner{background:#16A34A;border-radius:8px;padding:6px 20px;}"
            "#topBanner QLabel{color:#ffffff;background:transparent;font-weight:800;}"
        )
        b.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        b.hide()

        lay = QtWidgets.QHBoxLayout(b)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(8)
        self._banner_label = QtWidgets.QLabel("")
        self._banner_label.setStyleSheet("color:#ffffff;background:transparent;font-weight:800;")
        self._banner_label.setTextFormat(QtCore.Qt.PlainText)
        lay.addWidget(self._banner_label)

        self._banner = b
        self._banner_anim = None  # giữ tham chiếu animation để không bị GC

    def _notify(self, text: str, kind: str = "warning", ms: int = 1600):
        """Hiện thông báo ngắn ở top-center, tự mờ sau ms."""
        if not hasattr(self, "_banner"):
            self._init_top_banner()
        colors = {
            "warning": "#F59E0B",
            "info":    "#0EA5E9",
            "success": "#16A34A",
            "error":   "#EF4444",
        }
        bg = colors.get(kind, "#F59E0B")
        self._banner.setStyleSheet(
            f"#topBanner{{background:{bg};border-radius:8px;padding:5px 20px;}}"
            "#topBanner QLabel{color:#ffffff;background:transparent;font-weight:800;}"
        )

        self._banner_label.setText(text)
        self._banner.adjustSize()

        # căn giữa theo chiều ngang, cách mép trên 10px
        x = (self.width() - self._banner.width()) // 2
        self._banner.move(max(10, x), 10)
        self._banner.show()
        self._banner.raise_()

        eff = self._banner.graphicsEffect()
        if not isinstance(eff, QtWidgets.QGraphicsOpacityEffect):
            eff = QtWidgets.QGraphicsOpacityEffect(self._banner)
            self._banner.setGraphicsEffect(eff)
        eff.setOpacity(0.0)

        self._banner_anim = QtCore.QPropertyAnimation(eff, b"opacity", self)
        self._banner_anim.setDuration(280)
        self._banner_anim.setStartValue(0.0)
        self._banner_anim.setEndValue(1.0)
        self._banner_anim.start(QtCore.QAbstractAnimation.DeleteWhenStopped)

        QtCore.QTimer.singleShot(ms, self._fade_out_banner)

    def _fade_out_banner(self):
        if not hasattr(self, "_banner"):
            return
        eff = self._banner.graphicsEffect()
        if not isinstance(eff, QtWidgets.QGraphicsOpacityEffect):
            self._banner.hide()
            return
        anim = QtCore.QPropertyAnimation(eff, b"opacity", self)
        anim.setDuration(380)
        anim.setStartValue(eff.opacity())
        anim.setEndValue(0.0)
        def _done():
            self._banner.hide()
        anim.finished.connect(_done)
        anim.start(QtCore.QAbstractAnimation.DeleteWhenStopped)
        self._banner_anim = anim
    def resizeEvent(self, e: QtGui.QResizeEvent) -> None:
        super().resizeEvent(e)
        if hasattr(self, "_banner") and self._banner.isVisible():
            x = (self.width() - self._banner.width()) // 2
            self._banner.move(max(10, x), 10)

    def _apply_sidebar_btn_style(self, btn: QtWidgets.QToolButton):
        """
        Style nút sidebar theo trạng thái:
        - Thu gọn: icon-only, icon to (COLLAPSED_ICON), căn giữa.
        - Mở rộng: icon + text, icon to (EXPANDED_ICON), căn trái.
        """
        COLLAPSED_ICON = 26   # <<< ĐỔI KÍCH CỠ ICON KHI THU GỌN TẠI ĐÂY
        EXPANDED_ICON  = 26   # <<< ĐỔI KÍCH CỠ ICON KHI MỞ RỘNG TẠI ĐÂY
        BTN_HEIGHT     = 48   # <<< ĐỔI ĐỘ CAO NÚT (ảnh hưởng cảm giác “to”)

        label = btn.property("label") or ""
        btn.setStyleSheet("")
        if getattr(self, "_sb_collapsed", True):
            btn.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
            btn.setText("")
            btn.setToolTip(label if label else "")
            btn.setIconSize(QtCore.QSize(COLLAPSED_ICON, COLLAPSED_ICON))
            btn.setFixedHeight(BTN_HEIGHT)
            btn.setMinimumWidth(0)
            btn.setStyleSheet("text-align:center; padding:0; margin:0;")
        else:
            btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
            btn.setText(label)
            btn.setToolTip("")
            btn.setIconSize(QtCore.QSize(EXPANDED_ICON, EXPANDED_ICON))
            btn.setFixedHeight(BTN_HEIGHT)
            btn.setStyleSheet("text-align:left; padding:8px 12px 8px 6px; margin:0;")

    def showEvent(self, e: QtGui.QShowEvent) -> None:
        super().showEvent(e)
        if getattr(self, "_first_show_done", False):
            return
        self._first_show_done = True

        # >>> ĐẢM BẢO căn giữa theo màn hình thực khi show lần đầu
        if not getattr(self, "_ratio_geom_applied", False):
            self._apply_ratio_geometry()
            self._ratio_geom_applied = True
        # (tùy chọn) nếu muốn hoãn cả viewer:
        QtCore.QTimer.singleShot(100, self._build_inline_view)

        # Hoãn các lần fetch đầu
        QtCore.QTimer.singleShot(600, self.load_catalog)     # 600 ms sau khi hiển thị
        QtCore.QTimer.singleShot(800, self.load_menuagent)   # 800 ms sau khi hiển thị
        QtCore.QTimer.singleShot(0, lambda: force_dark_titlebar(self, True))

    def _set_sidebar_expanded(self, expanded: bool):
        want_collapsed = not expanded
        if want_collapsed == self._sb_collapsed:
            return
        self._sb_collapsed = want_collapsed

        # animate width
        w0 = self.sidebar.width()
        w1 = self._SB_EXPANDED_W if expanded else self._SB_COLLAPSED_W

        for prop in (b"minimumWidth", b"maximumWidth"):
            anim = QtCore.QPropertyAnimation(self.sidebar, prop, self)
            anim.setDuration(180)
            anim.setEasingCurve(QtCore.QEasingCurve.InOutCubic)
            anim.setStartValue(w0)
            anim.setEndValue(w1)
            anim.start()
            # giữ tham chiếu để không bị GC
            if not hasattr(self, "_sb_anims"):
                self._sb_anims = []
            self._sb_anims.append(anim)

        # sau animation, chuẩn hoá lại fixed width
        QtCore.QTimer.singleShot(190, lambda: self.sidebar.setFixedWidth(w1))


        # cập nhật style tất cả nút
        for btn in self._menu_buttons:
            self._apply_sidebar_btn_style(btn)
    def _on_sb_hover_timeout(self):
        self._set_sidebar_expanded(False)

    def _on_sidebar_enter(self, e):
        """Khi hover vào sidebar: mở rộng và tạm ẩn panel Detail nếu đang hiện."""
        # mở rộng ngay
        e.accept()
        self._sb_hover_timer.stop()
        self._set_sidebar_expanded(True)
        
        # nếu detail đang hiện -> ẩn tạm và nhớ trạng thái để khôi phục khi rời hover
        self._restoreDetailAfterHover = False
        if getattr(self, "_detailVisible", False):
            self._restoreDetailAfterHover = True
            # dùng lock=True để khóa về 0 width sau animation như nút mũi tên
            try:
                self._hide_detail(lock=True)
            except Exception:
                # fallback an toàn nếu hàm thay đổi tên về sau
                if hasattr(self, "detailPanel"):
                    self.detailPanel.setVisible(False)
                    self._detailVisible = False

    def _on_sidebar_leave(self, e):
        """Khi rời sidebar: bắt đầu đếm để thu gọn; đồng thời khôi phục Detail nếu cần."""
        e.accept()
        self._sb_hover_timer.start(120)

        # khôi phục Detail ngay khi rời hover (không đợi timer)
        if getattr(self, "_restoreDetailAfterHover", False):
            self._restoreDetailAfterHover = False
            try:
                self._show_detail()
            except Exception:
                if hasattr(self, "detailPanel"):
                    self.detailPanel.setVisible(True)
                    self._detailVisible = True

    # Click vùng trắng bảng => ẩn detail
    def eventFilter(self, obj, event):
        if obj is self.table.viewport() and event.type() == QtCore.QEvent.MouseButtonPress:
            if event.button() == QtCore.Qt.LeftButton:
                # tương thích Qt6 (position() trả QPointF), fallback Qt5
                pt = event.position().toPoint() if hasattr(event, "position") else event.pos()
                idx = self.table.indexAt(pt)

                if not idx.isValid():
                    self.table.clearSelection()
                    if self.detailPanel.isVisible():
                        self._hide_detail(lock=True)
                    return True

        if obj is getattr(self, "_resultCard", None) and event.type() == QtCore.QEvent.Resize:
            if self._logOverlay.isVisible():
                self._logOverlay.setGeometry(self._overlay_target_rect())
        return super().eventFilter(obj, event)

    def _collapse_to_zero_initial(self):
        total = max(1, self.split.size().width())
        self.detailPanel.setVisible(False)
        self.detailPanel.setMinimumWidth(0)
        self.detailPanel.setMaximumWidth(0)
        self.split.setSizes([total, 0])

    def _reset_progress_ui(self, clear_log: bool = False):
        try:
            self._progressTimer.stop(); self._heartbeatTimer.stop()
        except Exception:
            pass
        self._actionStartTs = None
        self._pendingTarget = 0
        self.donut.setState("idle"); self.donut.setValue(0)
        self.lblPercentBig.setText("")

        # Idle text (chia 2 dòng cho an toàn auto-wrap)
        self.lblLine1.setText("Chưa có tiến trình")
        self.lblLine2.setText("Click Install hoặc Uninstall để bắt đầu tiến trình")
        self.lblLine3.setText("")

        base = self.font().pointSizeF()
        idle_color = self._state_color("idle")
        self.lblLine1.setStyleSheet(f"background:transparent; font-size:{base+1:.1f}pt; font-weight:700; color:{idle_color};")
        self.lblLine2.setStyleSheet(f"background:transparent; font-size:{base:.1f}pt; font-weight:400; color:{idle_color};")
        self.lblLine3.setStyleSheet(f"background:transparent; font-size:{base:.1f}pt; font-weight:400; color:{idle_color};")

        self._refresh_progress_title_style()
        if clear_log: self.log.setPlainText("")
        self.donut.setPercentVisible(False)

    # ---------- Splitter watcher ----------
    def _on_splitter_moved(self, *_):
        if hasattr(self, "_splitPush") and self._splitPush: self._splitPush.stop()
        sizes = self.split.sizes()
        if len(sizes) >= 2 and sizes[1] <= 0:
            self._detailVisible = False
            self.detailPanel.setVisible(False)
            self.detailPanel.setMinimumWidth(0)
            self.detailPanel.setMaximumWidth(0)
        else:
            self.detailPanel.setVisible(True)
            self.detailPanel.setMaximumWidth(16777215)

    # ---------- Detail panel show/hide ----------
    def _target_detail_width(self) -> int:
        total = max(1, self.split.size().width())
        target = int(total * 0.48)
        return max(420, min(target, 720))

    def _show_detail(self):
        self._detailVisible = True
        target = self._target_detail_width()
        self.detailPanel.setVisible(True)
        self.detailPanel.setMinimumWidth(1)
        self.detailPanel.setMaximumWidth(max(1, target))
        total = max(1, self.split.size().width())
        r_target = max(0.0, min(1.0, target / total))
        if hasattr(self, "_splitPush") and self._splitPush:
            self._splitPush.animate_to_ratio(r_target, duration=460, overshoot_px=28)

    def _hide_detail(self, lock=False):
        if getattr(self, "_logOverlay", None) and self._logOverlay.isVisible():
            if getattr(self, "_logAnim", None):
                try: self._logAnim.stop()
                except Exception: pass
            self._hide_log_overlay()
            if hasattr(self, "btnToggleLog"):
                self.btnToggleLog.blockSignals(True)
                self.btnToggleLog.setChecked(False)
                self.btnToggleLog.blockSignals(False)

        self._detailVisible = False
        if hasattr(self, "_splitPush") and self._splitPush:
            self._splitPush.animate_hide(duration=360)

        def _finish_lock():
            self.detailPanel.setMinimumWidth(0)
            self.detailPanel.setMaximumWidth(0)
            self.detailPanel.setVisible(False)
        QtCore.QTimer.singleShot(370, _finish_lock)

    # ---------- Styles ----------
    def _apply_qss(self):
        self.setStyleSheet("""
            /* History – cột trái (nhãn) */
            QLabel[role="histKey"] {
                color:#334155;               /* slate-700 */
                font-weight:600;
            }

            /* History – cột phải (giá trị): chip/pill mặc định */
            QLabel[role="histValue"] {
                padding:4px 10px;
                border-radius:10px;
                border:1px solid #E5E7EB;    /* slate-200 */
                background:#F8FAFC;          /* slate-50 */
                color:#0F172A;               /* slate-900 */
                min-width: 180px;            /* dễ đọc, canh đều */
            }

            /* Theo loại mốc thời gian (dùng dynamic property tskind) */
            QLabel[role="histValue"][tskind="install_ok"] {
                background:#ECFDF5;          /* green-50  */
                border-color:#A7F3D0;        /* green-200 */
                color:#065F46;               /* green-800 */
            }
            QLabel[role="histValue"][tskind="reinstall_ok"] {
                background:#F0FDFA;          /* teal-50   */
                border-color:#99F6E4;        /* teal-200  */
                color:#0F766E;               /* teal-700  */
            }
            QLabel[role="histValue"][tskind="uninstall_ok"] {
                background:#FEF2F2;          /* red-50    */
                border-color:#FCA5A5;        /* red-300   */
                color:#991B1B;               /* red-800   */
            }
            QLabel[role="histValue"][tskind="update_available"] {
                background:#EFF6FF;          /* blue-50   */
                border-color:#93C5FD;        /* blue-300  */
                color:#1D4ED8;               /* blue-700  */
            }
            QLabel[role="histKey"] {
                background:#F3F6FB;
                border-radius:8px;
                margin:0;
                padding:8px 8px;           /* trước thường 8–12px -> giảm còn 2 trên/dưới */
                min-height: 0px;
                min-height:20px; 
            }

            QLabel[role="histValue"] {
                background:#ECFDF5;
                border:1px solid #BBF7D0;
                border-radius:8px;
                margin:0;
                padding:8px 10px;          /* mỏng lại */
                min-height: 0px;
                font-weight:600;
                min-height:20px; 
            }
            QLabel[role="histKey"], QLabel[role="histValue"] {
                font-size: 10pt;   /* hoặc 9.5pt tùy mắt bạn */
            }
                        QLabel[role="histValue"][tskind="install_fail"] {
                background:#FEF2F2;          /* red-50    */
                border-color:#FCA5A5;        /* red-300   */
                color:#991B1B;               /* red-800   */
            }
            QLabel[role="histValue"][tskind="reinstall_fail"] {
                background:#FEF2F2;
                border-color:#FCA5A5;
                color:#991B1B;
            }
            QLabel[role="histValue"][tskind="uninstall_fail"] {
                background:#FEF2F2;
                border-color:#FCA5A5;
                color:#991B1B;
            }

            QLabel#progressTitle, QLabel#progressText { background: transparent; }
            QWidget { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #EEF4FF,stop:1 #F7FBFF);
                      color:#0F172A; font:10.5pt "Segoe UI"; }
            /* ===== Sidebar (ONLY) – Minimal Dark tokens ===== */
            #sidebar {
            background: transparent;                  /* bỏ nền đen, dùng nền xám nhạt của content */
            border-right: 1px solid #E5E7EB;      /* border slate-200 */
            }

            /* ===== NỀN TRẮNG ĐANG CHỨA BUTTON: set ở viewport + holder ===== */
            QScrollArea#sidebarScroll { 
                background: transparent; 
                border: none;
            }
            /* viewport & holder – nền chứa button */
            QWidget#sidebarViewport { background: #F1F5F9; }
            
            #sidebarHolder { background: #F1F5F9; }
            
            #sidebar QToolButton {
            background: transparent;
            border: none;
            border-radius: 16px;
            color: #0F172A;                           /* dùng màu chữ mặc định của nội dung */
            padding: 6px 10px;
            font: 10.5pt "Segoe UI";
            }

            #sidebar QToolButton:hover {
            background: #E2E8F0;           /* đậm hơn #F1F5F9 để nổi */
            border: 2px solid #94A3B8; 
            }

            /* PRESSED: feedback rõ */
            #sidebar QToolButton:pressed {
                background: #CBD5E1;
                border: 2px solid #94A3B8;
            }
            #sidebar QToolButton:checked {
            background: #DBEAFE;        /* pill indigo giữ nguyên */
            border: none;
            color: #0F172A;
            font: 600 10.5pt "Segoe UI";
            }
            #sidebar QToolButton:checked:hover {
            border: 2px solid #60A5FA;     /* xanh border khi hover trên mục đã chọn */
            }
            /* TẮT focus ring hệ thống */
            #sidebar QToolButton:focus {
                outline: 0;
                border: none;
            }
            #appTitle { font:800 18pt "Segoe UI"; background: transparent; }
            
            QLabel#muted { color:#61708A; background: transparent;}
            QLineEdit { background:#FFFFFF; border:1px solid #E5E7EB; border-radius:12px; padding:8px 12px; }
            QLineEdit:focus { border-color:#2563EB; }

            QTableWidget { background:#FFFFFF; border:1px solid #E5E7EB; border-radius:12px; gridline-color:#EFF3F8; }
            QHeaderView::section { background:#F3F6FB; border:none; border-bottom:1px solid #E5E7EB; padding:10px; font-weight:600; color:#475569; }
            QTableWidget::item { padding:8px; }
            QTableWidget::item:selected { background:#E7F0FF; color:#0F172A; }
            QPlainTextEdit { background:#FAFAFA; border:1px solid #E5E7EB; border-radius:12px; padding:8px; font:10pt "Consolas"; }
            QLabel#detailTitle { font:700 13pt "Segoe UI"; background: transparent;}
            /* KPI value: to gấp đôi + bỏ nền */
            QLabel#kpiValue {
                font-size: 15pt;        /* ~ gấp đôi 10.5pt mặc định */
                font-weight: 600;
                background: transparent;
            }
            # QToolButton {
            #     color: #E5E7EB;
            # }
            # QToolButton:disabled { color:#6B7280; }
            # QToolButton::menu-indicator { image: none; }

        """)
        self.spinner.setStyleSheet("""
            QProgressBar { background:#EDF1F7; border:1px solid #E5E7EB; border-radius:10px; height:10px; }
            QProgressBar::chunk { background-color:#2563EB; border-radius:10px; }
        """)

    def _init_progress_fonts(self):
        f = float(getattr(self, "_ui_scale", 1.0))
        base = self.font().pointSizeF() * f
        for lab in (self.lblLine1, self.lblLine2, self.lblLine3):
            lab.setStyleSheet(f"background:transparent; font-size:{base:.1f}pt; font-weight:400;")
        self._refresh_progress_title_style()

    def _apply_progress_scale(self):
        f = float(getattr(self, "_ui_scale", 1.0))
        if f >= 0.999:
            return  # không cần scale

        # 1) Font lớn % (lblPercentBig)
        fp = self.lblPercentBig.font()
        fp.setPointSizeF(fp.pointSizeF() * f)
        self.lblPercentBig.setFont(fp)

        # 2) Layout margins / spacing trong khung Tiến trình + overlay
        for lay in (
            getattr(self, "_progress_rc", None),
            getattr(self, "_progress_row", None),
            getattr(self, "_progress_left", None),
            getattr(self, "_progress_right", None),
            getattr(self, "_progress_tools_layout", None),
            getattr(self, "_overlay_layout", None),
        ):
            if isinstance(lay, (QtWidgets.QBoxLayout, QtWidgets.QGridLayout)):
                m = lay.contentsMargins()
                lay.setContentsMargins(int(m.left()*f), int(m.top()*f), int(m.right()*f), int(m.bottom()*f))
                if lay.spacing() >= 0:
                    lay.setSpacing(int(lay.spacing()*f))

        # 3) Các nút (Xem chi tiết / Clear ngoài + Ẩn chi tiết / Clear overlay)
        for b in (getattr(self,'btnToggleLog',None),
                  getattr(self,'_btnClearMain',None),
                  getattr(self,'_btnHideOverlay',None),
                  getattr(self,'_btnClearOverlay',None)):
            if isinstance(b, QtWidgets.QPushButton):
                # chiều cao + padding + bo góc co theo tỉ lệ
                new_min_h = max(18, int(b.minimumHeight() * f) or int(36 * f))
                b.setMinimumHeight(new_min_h)
                b.setStyleSheet(
                    b.styleSheet() + 
                    f"\nSoftButton {{ padding:{max(2,int(8*f))}px {max(4,int(14*f))}px; border-radius:{max(4,int(12*f))}px; }}\n"
                )

    def _apply_status_emphasis(self, label: QtWidgets.QLabel):
        key_prefixes = [
            "Gỡ cài đặt thành công", "Gỡ cài đặt thất bại",
            "Cài đặt thành công", "Cài đặt thất bại",
            "Đang gỡ cài đặt", "Đang cài đặt",
        ]
        txt = label.text().strip()
        txt_norm = txt[:-1].strip() if txt.endswith(".") else txt

        base = self.font().pointSizeF()
        color = self._state_color(self.donut.state() if hasattr(self, 'donut') else 'idle')
        if any(txt_norm.startswith(k) for k in key_prefixes):
            label.setStyleSheet(f"background:transparent; font-size:{base+2:.1f}pt; font-weight:700; color:{color}; margin:0; padding:0;")
        else:
            label.setStyleSheet(f"background:transparent; font-size:{base:.1f}pt; font-weight:400; color:{color}; margin:0; padding:0;")

    def _state_color(self, st: str) -> str:
        st = (st or "").lower()
        if st == "working": return "#0073FF"
        if st == "ok": return "#16A34A"
        if st == "err": return "#FF0000"
        return "#64748B"

    def _refresh_progress_title_style(self):
        f = float(getattr(self, "_ui_scale", 1.0))
        base = self.font().pointSizeF() * f
        color = self._state_color(self.donut.state() if hasattr(self, 'donut') else 'idle')
        # căn cứ style cũ: font-weight:700; margin-bottom:25px; margin-top:15px
        self.secTitle.setStyleSheet(
            f"background:transparent; font-size:{(base*1.35):.1f}pt; font-weight:700; "
            f"color:{color}; margin-bottom:{int(25*f)}px; margin-top:{int(15*f)}px;"
        )

    
    # ---------- Worker manage ----------
    def _track(self, w: Worker):
        self._workers.append(w)
        w.success.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        w.failure.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self.pool.start(w)

    def set_busy(self, busy, text=None):
        if text is not None: self.status.setText(text)
        self.spinner.setVisible(busy)

    # ----- Offline popup helpers -----
    def _show_offline_popup(self, detail_text: str = ""):
        """Hiện 1 QMessageBox không modal, chỉ tạo 1 lần."""
        # nếu đã có popup rồi thì chỉ cập nhật text
        if self._offlineBox and self._offlineBox.isVisible():
            if detail_text:
                self._offlineBox.setDetailedText(str(detail_text))
            self._offlineBox.raise_()
            self._offlineBox.activateWindow()
            return

        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Lỗi mạng")
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setText("Không thể kết nối đến máy chủ.")
        box.setInformativeText("Ứng dụng sẽ tự thử lại khi có mạng.")
        if detail_text:
            # dùng DetailedText để không quá dài ở phần chính
            box.setDetailedText(str(detail_text))
        box.setStandardButtons(QtWidgets.QMessageBox.Ok)
        box.setModal(False)                 # KHÔNG modal
        box.show()
        self._offlineBox = box

    def _hide_offline_popup(self):
        if self._offlineBox:
            try:
                if self._offlineBox.isVisible():
                    self._offlineBox.close()
            except Exception:
                pass
            self._offlineBox = None

    # ---------- Network monitor ----------
    def _server_url_and_headers(self):
        cfg = load_cfg()
        server = cfg.get("server_url", DEFAULT_CFG["server_url"]).rstrip("/")
        headers = {"Authorization": f"Bearer {cfg.get('token', DEFAULT_CFG['token'])}"}
        return server, headers

    def _probe_network_async(self):
        """Chạy kiểm tra mạng bằng thread để không block UI."""
        if getattr(self, "_probe_busy", False):
            return
        self._probe_busy = True

        w = Worker(self._probe_network_once)
        w.success.connect(self._on_probe_done)
        # clear busy ở cả hai nhánh
        w.success.connect(lambda *_: setattr(self, "_probe_busy", False))
        w.failure.connect(lambda *_: (setattr(self, "_probe_busy", False), self._on_probe_done(False)))
        self._track(w)


    def _probe_network_once(self):
        """Trả True nếu online/HTTP 200~399, False nếu lỗi."""
        try:
            server, headers = self._server_url_and_headers()
            # HEAD nhanh; nếu server không hỗ trợ HEAD sẽ 405 => fallback GET nhẹ.
            try:
                r = requests.head(f"{server}/api/softwares", headers=headers, timeout=3.5)
                code = r.status_code
                return (200 <= code < 400)
            except Exception:
                r = requests.get(f"{server}/api/softwares", headers=headers, timeout=4.5, stream=True)
                r.close()
                code = getattr(r, "status_code", 0)
                return (200 <= code < 400)
        except Exception:
            return False

    def _on_probe_done(self, is_online: bool):
        # Hysteresis: cần 2 lần LIÊN TIẾP để đổi trạng thái (giảm nháy)
        if is_online:
            self._probe_ok_count += 1
            self._probe_fail_count = 0
        else:
            self._probe_fail_count += 1
            self._probe_ok_count = 0

        want_online  = (self._probe_ok_count   >= 2)
        want_offline = (self._probe_fail_count >= 2)

        # Chưa đủ ngưỡng -> giữ nguyên, không đụng UI
        if not want_online and not want_offline:
            return

        new_state = True if want_online else False
        if self._net_online is None or self._net_online != new_state:
            self._net_online = new_state
            if not self._net_online:
                self.status.setText("Ngoại tuyến – đang chờ mạng…")
                if not self._net_warned:
                    self._net_warned = True
                    self._show_offline_popup("")
            else:
                self.status.setText("Đã kết nối – đang đồng bộ dữ liệu…")
                self._net_warned = False
                self._hide_offline_popup()
                self._refresh_all()



    # ---------- Data ----------
    def load_catalog(self):
        self.set_busy(True, "Đang tải danh mục…")
        w = Worker(api_get_catalog)
        w.success.connect(self._on_catalog_ok)
        w.failure.connect(self._on_catalog_err)
        self._track(w)
        
    def _on_catalog_err(self, e):
        self.set_busy(False, "Lỗi mạng – không tải được danh mục.")
        self._net_online = False
        self.status.setText("Ngoại tuyến – đang chờ mạng…")
        # hiện non-modal (nếu chưa hiện) và ghi chi tiết sang DetailedText
        self._show_offline_popup(str(e))

    def _on_catalog_ok(self, data):
        try: data.sort(key=lambda s:(s.get("name",""), s.get("version","")))
        except: pass
        self._softs = data

        # giữ installed và status chỉ cho ids còn tồn tại
        if self._installed:
            catalog_ids = {str(s.get("id","")) for s in self._softs}
            before = set(self._installed)
            self._installed &= catalog_ids
            if self._installed != before: _save_installed_state(self._installed)

        catalog_ids = {str(s.get("id","")) for s in self._softs}
        if hasattr(self, "_status_by_id"):
            before = dict(self._status_by_id)
            self._status_by_id = {sid: st for sid, st in self._status_by_id.items() if sid in catalog_ids}
            if self._status_by_id != before: _save_status_state(self._status_by_id)
        if hasattr(self, "_status_action_by_id"):
            before_act = dict(self._status_action_by_id)
            self._status_action_by_id = {sid: t for sid, t in self._status_action_by_id.items() if sid in catalog_ids}
            if self._status_action_by_id != before_act:
                _save_status_action(self._status_action_by_id)

        # NEW: prune installed_versions to existing ids
        if hasattr(self, "_installed_versions"):
            before_ver = dict(self._installed_versions)
            self._installed_versions = {sid: ver for sid, ver in self._installed_versions.items() if sid in catalog_ids}
            if self._installed_versions != before_ver:
                _save_installed_versions(self._installed_versions)
        # dọn _ts_by_id chỉ giữ app còn trong catalog
        before_ts = dict(self._ts_by_id)
        self._ts_by_id = {sid: d for sid, d in self._ts_by_id.items() if sid in catalog_ids}
        if self._ts_by_id != before_ts:
            _save_time_state(self._ts_by_id)

        # NEW: phát hiện "có bản cập nhật" và đóng dấu thời gian nếu lần đầu thấy
        self._check_updates_from_catalog()

        self._update_kpis(True)
        self.apply_filter()
        self.set_busy(False, "Đã tải danh mục")

        # NEW: nếu đang chọn phần mềm nào, refresh history labels
        if self._current and self._current.get("id"):
            self._refresh_history_labels(str(self._current.get("id")))

    def _check_updates_from_catalog(self):
        now_ts = self._stamp()
        changed = False
        for s in self._softs:
            sid = str(s.get("id","")); ver = str(s.get("version",""))
            inst_ver = self._installed_versions.get(sid, "")
            if inst_ver and ver and ver != inst_ver:
                # có bản mới trên server
                d = self._ts_by_id.get(sid, {})
                if not d.get("update_available"):
                    d = dict(d); d["update_available"] = now_ts
                    self._ts_by_id[sid] = d
                    changed = True
        if changed:
            _save_time_state(self._ts_by_id)

    def _parse_ts(self, s: str) -> QtCore.QDateTime:
        if not s:
            return QtCore.QDateTime()
        dt = QtCore.QDateTime.fromString(s, "HH:mm:ss dd/MM/yyyy")
        return dt if dt.isValid() else QtCore.QDateTime()

    def _is_failed_now(self, sid: str) -> bool:
        """True nếu mốc GẦN NHẤT là fail (install/reinstall/uninstall)."""
        d = self._ts_by_id.get(sid, {}) or {}

        oks = [
            self._parse_ts(d.get("install_ok", "")),
            self._parse_ts(d.get("reinstall_ok", "")),
            self._parse_ts(d.get("uninstall_ok", "")),
        ]
        fails = [
            self._parse_ts(d.get("install_fail", "")),
            self._parse_ts(d.get("reinstall_fail", "")),
            self._parse_ts(d.get("uninstall_fail", "")),
        ]

        latest_ok = max((t for t in oks if t.isValid()), default=QtCore.QDateTime())
        latest_fail = max((t for t in fails if t.isValid()), default=QtCore.QDateTime())

        if not latest_ok.isValid() and not latest_fail.isValid():
            return False
        return latest_fail.isValid() and (not latest_ok.isValid() or latest_fail > latest_ok)

    def _update_kpis(self, animated=False):
        # TOTAL
        total = len(self._softs)

        # INSTALLED
        installed_cnt = len(self._installed)

        # FAILED: có bất kỳ mốc fail
        catalog_ids = {str(s.get("id","")) for s in self._softs}
        failed_cnt = sum(1 for sid in catalog_ids if self._is_failed_now(sid))

        # UPDATE AVAILABLE: có mốc update_available hoặc version khác
        def _is_update_available(s) -> bool:
            sid = str(s.get("id",""))
            ver_srv = str(s.get("version",""))
            ver_inst = self._installed_versions.get(sid, "")
            has_mark = bool((self._ts_by_id.get(sid, {}) or {}).get("update_available"))
            return has_mark or (ver_inst and ver_srv and ver_inst != ver_srv)

        update_cnt = sum(1 for s in self._softs if _is_update_available(s))

        for card, val in (
            (self.k1, total),
            (self.k2, installed_cnt),
            (self.k3, failed_cnt),
            (self.k4, update_cnt),
        ):
            card.setValue(val if animated else val)

    def _kpi_filter(self, mode: str):
        """
        mode: all | installed | failed | update
        """
        self._kpi_mode = mode or "all"
        self.apply_filter()  # tái dùng bộ lọc hiện có (sẽ được sửa ở dưới)

    def apply_filter(self):
        q = self.search.text().strip().lower()

        # bước 1: lọc theo KPI mode
        mode = getattr(self, "_kpi_mode", "all")

        def _is_failed_sid(sid: str) -> bool:
            d = self._ts_by_id.get(sid, {}) or {}
            return bool(d.get("install_fail") or d.get("reinstall_fail") or d.get("uninstall_fail"))

        def _is_update_avail(s) -> bool:
            sid = str(s.get("id",""))
            ver_srv = str(s.get("version",""))
            ver_inst = self._installed_versions.get(sid, "")
            has_mark = bool((self._ts_by_id.get(sid, {}) or {}).get("update_available"))
            return has_mark or (ver_inst and ver_srv and ver_inst != ver_srv)

        base = self._softs
        if mode == "installed":
            base = [s for s in base if str(s.get("id","")) in self._installed]
        elif mode == "failed":
            base = [s for s in base if self._is_failed_now(str(s.get("id","")))]

        elif mode == "update":
            base = [s for s in base if _is_update_avail(s)]
        # else: all -> giữ nguyên

        # bước 2: áp dụng text search (nếu có)
        if not q:
            self._filtered = list(base)
        else:
            def hit(s):
                return (q in (s.get("name","").lower())
                        or q in (s.get("id","").lower())
                        or q in (s.get("description","").lower()))
            self._filtered = [s for s in base if hit(s)]

        self._fill_table()


    def _fill_table(self):
        T = self.table; T.setRowCount(0)
        self._row_by_id = {}
        for s in self._filtered:
            r = T.rowCount(); T.insertRow(r)
            T.setRowHeight(r, T.verticalHeader().defaultSectionSize())
            T.setItem(r,0, QtWidgets.QTableWidgetItem(s.get("name","")))
            T.setItem(r,1, QtWidgets.QTableWidgetItem(s.get("version","")))
            T.setItem(r,2, QtWidgets.QTableWidgetItem(s.get("id","")))
            T.setItem(r,3, QtWidgets.QTableWidgetItem(s.get("description","")))

            sid = str(s.get("id",""))
            state = self._status_by_id.get(sid, "idle")
            action_text = self._status_action_by_id.get(sid, "")
            T.setCellWidget(r, 4, self._status_widget(state, action_text))

            self._row_by_id[sid] = r
            self._apply_status_col_width_auto()

    def _update_install_button_label(self):
        if not self._current:
            self.btnInstall.setText("Install"); return
        sid = str(self._current.get("id",""))
        self.btnInstall.setText("ReInstall" if sid in self._installed else "Install")

    def on_select(self):
        # đóng overlay log nếu đang mở
        if getattr(self, "_logOverlay", None) and self._logOverlay.isVisible():
            if getattr(self, "_logAnim", None):
                try:
                    if self._logAnim.state() != QtCore.QAbstractAnimation.Stopped:
                        self._logAnim.stop()
                except Exception:
                    pass
            if getattr(self, "btnToggleLog", None):
                self.btnToggleLog.setChecked(False)
            else:
                self._hide_log_overlay()

        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return

        i = rows[0].row()
        s = self._filtered[i]
        self._current = s

        self.detailTitle.setText(f"{s.get('name','(no name)')} • v{s.get('version','')}")
        self.detailSub.setText(f"ID: {s.get('id','')}  —  {s.get('description','')}")
        self._update_install_button_label()
        self._show_detail()

        # history theo app hiện tại
        self._refresh_history_labels(str(s.get("id","")))

        # ---- QUAN TRỌNG: xử lý panel tiến trình theo app đang xem / app đang chạy
        sid_now = str(s.get("id",""))
        if self._running and self._action_sid:
            if sid_now == self._action_sid:
                # đang quay lại đúng app đang chạy -> đồng bộ UI tiến trình, KHÔNG reset timer
                self._sync_progress_view()
            else:
                # đang xem app khác khi có tiến trình chạy ngầm -> hiển thị mặc định
                self._show_default_progress_view_for_non_running()
        else:
            # không có tiến trình nào chạy -> UI mặc định + xóa log cho fresh
            self._reset_progress_ui(clear_log=True)


    def _set_buttons_running(self, running: bool):
        self._running = running
        self.btnInstall.setEnabled(not running)
        self.btnUninst.setEnabled(not running)

    def _server_url_and_headers(self):
        cfg = load_cfg()
        server = (cfg.get("server_url", DEFAULT_CFG["server_url"]) or "").rstrip("/")
        headers = {"Authorization": f"Bearer {cfg.get('token', DEFAULT_CFG['token'])}"}
        return server, headers

    def _api_report_user(self, sid: str, action: str, status_ok: bool, log_text: str, exit_code: int, version: str = ""):
        """
        Report về server theo schema /selfsoft/api/report (fallback /api/report nếu 404)
        """
        server, headers = self._server_url_and_headers()
        payload = {
            "hostname": HOSTNAME,
            "soft_id":  sid,
            "action":   (action or "install").lower(),
            "context":  "user",
            "status":   "done" if status_ok else "fail",
            "log":      log_text or "",
            "exit_code": exit_code,
            "version":  version or "",
        }
        try:
            r = requests.post(f"{server}/selfsoft/api/report", json=payload, headers=headers, timeout=10)
            if r.status_code == 404:
                r = requests.post(f"{server}/api/report", json=payload, headers=headers, timeout=10)
            r.raise_for_status()
        except Exception as e:
            # Không chặn UI nếu report fail; chỉ ghi log nền
            print("[WARN] report(user) failed:", e)

    def _on_user_action_done(self, sid: str, action: str, data: dict):
        """
        Sau khi chạy lệnh user xong: vừa report server vừa đẩy về _on_action_ok để UI/History update giống System.
        """
        try:
            ec = int(data.get("exit_code", 1))
        except Exception:
            ec = 1
        out = (data.get("stdout") or "").strip()
        err = (data.get("stderr") or "").strip()
        merged_log = (out + ("\n" if out and err else "") + err).strip()

        # Report về server (USER context)
        self._api_report_user(sid, action, status_ok=(ec == 0), log_text=merged_log, exit_code=ec)

        # Đẩy về nhánh xử lý chung để cập nhật UI/History (giống System)
        # _on_action_ok sẽ tự hiển thị pass/fail theo exit_code và làm mọi thứ còn lại.
        data2 = {"status": "ok", "exit_code": ec, "stdout": out, "stderr": err, "soft_id": sid}
        self._on_action_ok(data2, action)

    # ---------- Actions ----------
    def run_action(self, action):
        if not self._current:
            self._toast("Chọn phần mềm trước đã."); return
        if self._running: return

        sid = str(self._current.get("id"))
        # Ghi lại trạng thái trước khi chạy để phân biệt reinstall
        self._was_installed_before = (sid in self._installed)

        name = self._current.get("name", sid)
        self._pending_action = action
        self._set_buttons_running(True)

        # NEW: đánh dấu reinstall?
        self._is_reinstall = (action == "install" and sid in self._installed)
        self._action_sid = sid

        # --- Lấy context từ server catalog (mặc định system) ---
        ctx = str(self._current.get("default_context", "system")).strip().lower()

        self._start_progress()
        self._append_log(f"\n[{action.upper()}] {name}\n")
        self._append_log(f"• {self._stamp()} BẮT ĐẦU\n")

        verb = "Cài đặt" if action == "install" else "Gỡ cài đặt"
        self.lblLine1.setText(f"Đang {verb.lower()}…")
        self.lblLine2.setText("")
        self.lblLine3.setText("")
        self._apply_status_emphasis(self.lblLine1)
        self._apply_status_emphasis(self.lblLine2)
        self._apply_status_emphasis(self.lblLine3)

        # === USER PATH: chạy trực tiếp trong UI, không qua service ===
        if ctx == "user":
            # chọn lệnh theo action (reinstall map về install)
            if action == "install":
                cmd = (self._current.get("user_install_cmd") or "").strip()
            elif action == "uninstall":
                cmd = (self._current.get("user_uninstall_cmd") or "").strip()
            else:
                cmd = (self._current.get("user_install_cmd") or "").strip()

            self._append_log("• Chạy trực tiếp bằng quyền USER (không qua service)…\n")

            if not cmd:
                # Thiếu lệnh (user) -> log + label + report fail + đẩy về nhánh chung để UI update
                self._append_log("❌ Thiếu lệnh (user)\n")
                self.lblLine1.setText("❌ Thiếu lệnh (user)")
                # Report fail về server
                self._api_report_user(sid, action, status_ok=False, log_text="Thiếu lệnh (user)", exit_code=1)
                # Đưa qua _on_action_ok để UI/History thống nhất
                data = {"status":"ok","exit_code":1,"stdout":"","stderr":"Thiếu lệnh (user)","soft_id":sid}
                self._on_action_ok(data, action)
                return

            self.set_busy(True, f"Đang {action} {name}…")
            w = Worker(_run_user_cmd, cmd)
            w.success.connect(lambda data, _sid=sid, _act=action: self._on_user_action_done(_sid, _act, data))
            w.failure.connect(lambda e: self._on_action_err(f"User-run error: {e}"))
            self._track(w)
            return

        # === SYSTEM PATH: giữ nguyên như cũ (gọi service local) ===
        self._append_log("• Đang gửi yêu cầu tới service local…\n")
        self.set_busy(True, f"Đang {action} {name}…")
        w = Worker(api_run, sid, action)
        w.success.connect(lambda data, act=action: self._on_action_ok(data, act))
        w.failure.connect(lambda e: self._on_action_err(f"Service error: {e}"))
        self._track(w)


    def _on_action_ok(self, data, action):
        ok_shape = isinstance(data, dict) and data.get("status") == "ok"
        if not ok_shape:
            self._on_action_err(str(data)); return

        ec  = data.get("exit_code", 1)
        out = data.get("stdout","") or ""
        err = data.get("stderr","") or ""
        if out.strip(): self._append_log("\n[STDOUT]\n" + out + ("" if out.endswith("\n") else "\n"))
        if err.strip(): self._append_log("\n[STDERR]\n" + err + ("" if err.endswith("\n") else "\n"))

        sid = self._current.get("id") if self._current else self._action_sid
        sid = str(sid) if sid is not None else None

        if ec == 0:
            self._append_log(f"• {self._stamp()} HOÀN TẤT (EXIT=0)\n")
            self._append_log("✅ Thành công\n")
            if action == "install" and sid:
                # status
                self._set_row_status(sid, "ok", "ReInstall" if self._is_reinstall else "Install")
                self._apply_status_col_width_auto()
                # persist installed & version
                self._installed.add(sid); _save_installed_state(self._installed)
                ver = ""
                try:
                    # tìm version hiện tại trong danh sách đã lọc/đầy đủ
                    ver = next((str(s.get("version","")) for s in self._softs if str(s.get("id","")) == sid), "")
                except:
                    ver = ""
                self._installed_versions[sid] = ver
                _save_installed_versions(self._installed_versions)
                # đánh dấu thời gian
                key = "reinstall_ok" if self._is_reinstall else "install_ok"
                self._set_time(sid, key, self._stamp())
                # XÓA mốc fail tương ứng
                self._clear_fail_mark(sid)
                # clear mốc update_available vì đã cài phiên bản mới
                self._set_time(sid, "update_available", "")
                self.btnInstall.setText("ReInstall")


            elif action == "uninstall" and sid:
                self._set_row_status(sid, "ok", "Uninstall")
                self._apply_status_col_width_auto()
                if sid in self._installed: self._installed.remove(sid)
                _save_installed_state(self._installed)
                # remove installed version khi đã gỡ
                if sid in self._installed_versions:
                    self._installed_versions.pop(sid, None)
                    _save_installed_versions(self._installed_versions)
                # đánh dấu thời gian gỡ
                self._set_time(sid, "uninstall_ok", self._stamp())
                # XÓA mốc fail tương ứng
                self._clear_fail_mark(sid)
                self.btnInstall.setText("Install")


            self._finish_progress(True)
            self.set_busy(False, "Sẵn sàng")
            verb_done = "Cài đặt" if action == "install" else "Gỡ cài đặt"
            dur_txt = f"{(time.time()-self._actionStartTs):.2f}s" if self._actionStartTs else "xong"
            self.lblLine1.setText(f"{verb_done} thành công.")
            self.lblLine2.setText(f"Thời lượng: {dur_txt}")
            self.lblLine3.setText("")
            self._apply_status_emphasis(self.lblLine1)
            self._apply_status_emphasis(self.lblLine2)
            self._apply_status_emphasis(self.lblLine3)
            self._set_buttons_running(False)

            # NEW: ép UI history đúng theo action vừa chạy thành công
            if sid:
                # Nút ReInstall thực chất là action="install" + cờ _is_reinstall
                mode = "reinstall" if (action == "install" and self._is_reinstall) else action
                self._enforce_history_visibility(mode, sid, success=True)
            # >>> Recalc KPI để số FAILED về 0 ngay
            self._update_kpis()

        else:
            self._append_log(f"• {self._stamp()} KẾT THÚC VỚI LỖI (EXIT={ec})\n")
            self._append_log(f"❌ Thất bại (exit={ec})\n")
            self._finish_progress(False)
            self.set_busy(False, "Sẵn sàng")
            verb_fail = "Cài đặt" if action == "install" else "Gỡ cài đặt"
            dur_txt = f"{(time.time()-self._actionStartTs):.2f}s" if self._actionStartTs else ""
            self.lblLine1.setText(f"{verb_fail} thất bại.")
            self.lblLine2.setText(f"Thời lượng: {dur_txt}" if dur_txt else "")
            self.lblLine3.setText("Vui lòng thử lại hoặc liên hệ bộ phận IT.")
            self._apply_status_emphasis(self.lblLine1)
            self._apply_status_emphasis(self.lblLine2)
            self._apply_status_emphasis(self.lblLine3)

            if sid:
                # cập nhật status text cột Trạng thái
                if action == "install":
                    action_txt = "ReInstall Failed" if self._is_reinstall else "Install Failed"
                elif action == "uninstall":
                    action_txt = "Uninstall Failed"
                else:
                    action_txt = "Failed"
                self._set_row_status(sid, "err", action_txt)
                self._apply_status_col_width_auto()
                # ---- GHI TIMESTAMP FAIL
                now = self._stamp()
                if action == "install":
                    if self._is_reinstall:
                        self._set_time(sid, "reinstall_fail", now)
                    else:
                        self._set_time(sid, "install_fail", now)
                elif action == "uninstall":
                    self._set_time(sid, "uninstall_fail", now)

                # ép UI history hiển thị đúng 1 dòng fail
                mode = "reinstall" if (action == "install" and self._is_reinstall) else action
                self._enforce_history_visibility(mode, sid, success=False)
            self._update_kpis()
            self._set_buttons_running(False)

    def _on_action_err(self, msg):
        self._append_log(f"❌ {msg}\n")
        self._append_log(f"• {self._stamp()} KẾT THÚC VỚI LỖI\n")
        self._finish_progress(False)
        self.set_busy(False, "Sẵn sàng")
        self._set_buttons_running(False)
        self._update_install_button_label()
        self._toast("Không kết nối được service local.", True)
        self.lblLine1.setText("Thao tác thất bại do không kết nối được dịch vụ cục bộ.")
        self.lblLine2.setText("")
        self.lblLine3.setText("Vui lòng thử lại hoặc liên hệ IT.")
        self._apply_status_emphasis(self.lblLine1)
        self._apply_status_emphasis(self.lblLine2)
        self._apply_status_emphasis(self.lblLine3)

        if self._current and self._current.get("id"):
            sid = str(self._current.get("id"))
            act = (self._pending_action or "").lower()
            # cập nhật status text của cột
            if act == "install":
                action_txt = "ReInstall Failed" if getattr(self, "_is_reinstall", False) else "Install Failed"
            elif act == "uninstall":
                action_txt = "Uninstall Failed"
            else:
                action_txt = "Failed"
            self._set_row_status(sid, "err", action_txt)
            self._apply_status_col_width_auto()
            # ---- GHI TIMESTAMP FAIL
            now = self._stamp()
            if act == "install":
                if getattr(self, "_is_reinstall", False):
                    self._set_time(sid, "reinstall_fail", now)
                    mode = "reinstall"
                else:
                    self._set_time(sid, "install_fail", now)
                    mode = "install"
            elif act == "uninstall":
                self._set_time(sid, "uninstall_fail", now)
                mode = "uninstall"
            else:
                mode = "install"

            # ép UI history hiển thị đúng 1 dòng fail
            self._enforce_history_visibility(mode, sid, success=False)
            self._update_kpis()



    # ---------- Progress & Logs helpers ----------
    def _start_progress(self):
        self._actionStartTs = time.time()
        self._last_progress_state = "working"
        self._last_progress_value = 0.0

        self.donut.setState("working")
        self.donut.setValue(0)
        self.donut.setPercentVisible(True)

        self._pendingTarget = 90
        self._progressTimer.start()
        self._heartbeatTimer.start()
        self._refresh_progress_title_style()


    def _finish_progress(self, success: bool):
        self._progressTimer.stop()
        self._heartbeatTimer.stop()

        if success:
            self._last_progress_state = "ok"
            self._last_progress_value = 100.0
            # chỉ cập nhật widget nếu đang xem đúng app
            if self._is_viewing_action():
                self.donut.setValue(100)
                self.donut.setState("ok")
        else:
            self._last_progress_state = "err"
            # không ép 100 khi lỗi, giữ % hiện có
            if self._is_viewing_action():
                self.donut.setState("err")

        if self._actionStartTs:
            dur = time.time() - self._actionStartTs
            self._append_log(f"• Thời lượng: {dur:.2f}s\n")

        self._refresh_progress_title_style()


    def _tick_progress(self):
        # Tính toán % mới, luôn cập nhật snapshot; chỉ đẩy lên UI nếu đang xem đúng app
        cur = float(self._last_progress_value)
        target = float(self._pendingTarget)
        if cur < target:
            step = max(1.0, (target - cur) * 0.08)
            cur = min(target, cur + step)

        self._last_progress_value = cur  # lưu snapshot

        if self._is_viewing_action():
            # đang xem đúng app -> cập nhật widget
            self.donut.setValue(cur)
            self.donut.update()


    def _heartbeat_log(self):
        # chỉ append log khi đang xem đúng app để tránh lẫn log vào app khác
        if not self._is_viewing_action():
            return
        dots = "." * ((int(time.time() - self._actionStartTs) % 3) + 1) if self._actionStartTs else "..."
        self._append_log(f"• Đang xử lý{dots}\n")


    # ---------- Log overlay controls ----------
    def _overlay_target_rect(self) -> QtCore.QRect:
        f = float(getattr(self, "_ui_scale", 1.0))
        m = int(14 * f)
        r = self._resultCard.rect()
        return r.adjusted(m, m, -m, -m)


    def _toggle_log_overlay(self, checked: bool):
        if checked:
            self._show_log_overlay(); self.btnToggleLog.setText("Ẩn chi tiết")
        else:
            self._hide_log_overlay(); self.btnToggleLog.setText("Xem chi tiết")

    def _show_log_overlay(self):
        tgt = self._overlay_target_rect()
        start = QtCore.QRect(tgt.x(), tgt.y() + tgt.height(), tgt.width(), 0)
        self._logOverlay.setGeometry(start); self._logOverlay.show(); self._logOverlay.raise_()
        self._logAnim = QtCore.QPropertyAnimation(self._logOverlay, b"geometry", self)
        self._logAnim.setDuration(420); self._logAnim.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        self._logAnim.setStartValue(start); self._logAnim.setEndValue(tgt)
        self._logAnim.start()
        self.btnToggleLog.setEnabled(False)
        self._logAnim.finished.connect(lambda: self.btnToggleLog.setEnabled(True))

    def _hide_log_overlay(self):
        tgt = self._overlay_target_rect()
        end = QtCore.QRect(tgt.x(), tgt.y() + tgt.height(), tgt.width(), 0)
        self._logAnim = QtCore.QPropertyAnimation(self._logOverlay, b"geometry", self)
        self._logAnim.setDuration(380); self._logAnim.setEasingCurve(QtCore.QEasingCurve.InCubic)
        self._logAnim.setStartValue(self._logOverlay.geometry()); self._logAnim.setEndValue(end)
        self._logAnim.finished.connect(self._logOverlay.hide); self._logAnim.start()
        self.btnToggleLog.setEnabled(False)
        self._logAnim.finished.connect(lambda: self.btnToggleLog.setEnabled(True))

    def _clear_log(self):
        try:
            if hasattr(self, "log") and self.log is not None:
                self.log.clear(); self.log.moveCursor(QtGui.QTextCursor.End)
        except Exception:
            pass

    def _status_widget(self, state: str = "idle", action_text: str = "") -> QtWidgets.QWidget:
        """Ô trạng thái: icon vuông + chữ kết quả (xanh/đỏ đậm), an toàn DPI/scale."""
        w = QtWidgets.QWidget()
        w.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent;")

        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(8)

        # Kích thước icon thích ứng DPI (≈24px ở 125%)
        fm = w.fontMetrics()
        icon_px = max(22, int(fm.height() * 1.10))

        icon = QtWidgets.QLabel()
        icon.setFixedSize(icon_px, icon_px)
        icon.setAlignment(QtCore.Qt.AlignCenter)
        icon.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        icon.setContentsMargins(0, 0, 0, 0)
        # ⚠️ BỎ dòng sau để tránh kéo giãn/đè khi DPI khác nhau:
        # icon.setScaledContents(True)

        base = "border-radius:6px; font-weight:700;"

        txt = QtWidgets.QLabel(action_text or "")
        txt.setStyleSheet("font-weight:700; background: transparent;")
        txt.setWordWrap(False)
        txt.setAlignment(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)
        txt.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        txt.setContentsMargins(0, 0, 0, 0)
        # đảm bảo vùng text không thấp hơn icon (tránh cảm giác icon chèn chữ)
        txt.setMinimumHeight(icon_px)

        if state == "ok":
            icon.setText("✓")
            icon.setStyleSheet(f"QLabel{{background:#16A34A;color:#FFFFFF;border:1px solid #16A34A;{base}}}")
            if action_text:
                txt.setStyleSheet("font-weight:700; color:#16A34A; background: transparent;")
        elif state == "err":
            icon.setText("✕")
            icon.setStyleSheet(f"QLabel{{background:#EF4444;color:#FFFFFF;border:1px solid #EF4444;{base}}}")
            if action_text:
                txt.setStyleSheet("font-weight:700; color:#EF4444; background: transparent;")
        else:
            icon.setText("")
            icon.setStyleSheet(f"QLabel{{background:#FFFFFF;color:#FFFFFF;border:1px solid #E5E7EB;{base}}}")
            txt.setText("")  # idle: không hiện chữ

        lay.addWidget(icon, 0, QtCore.Qt.AlignVCenter)
        lay.addWidget(txt, 1, QtCore.Qt.AlignVCenter)
        lay.setStretch(0, 0)
        lay.setStretch(1, 1)

        # Gợi ý cho bảng chọn chiều cao hàng an toàn ngay cả khi header đang thấp
        w.setMinimumHeight(icon_px + 6)

        return w


    def _any_status_chip_present(self) -> bool:
        """
        Trả True nếu có ít nhất 1 hàng có chip/trạng thái hiển thị,
        dựa trên dữ liệu status/text đã lưu.
        """
        try:
            status_map = dict(getattr(self, "_status_by_id", {}) or {})
            act_map    = dict(getattr(self, "_status_action_by_id", {}) or {})
            # Duyệt tất cả soft hiện có trong bảng (ưu tiên id thực tế đang render)
            row_count = self.table.rowCount() if hasattr(self, "table") else 0
            for r in range(row_count):
                # Lấy id từ cột 2 (ID)
                item = self.table.item(r, 2)
                sid = item.text().strip() if item else ""
                if not sid:
                    continue
                st  = (status_map.get(sid, "idle") or "").lower().strip()
                txt = (act_map.get(sid, "") or "").strip()
                if st in ("working", "ok", "err") or txt:
                    return True
            return False
        except Exception:
            # Fallback an toàn: nếu có lỗi, coi như không có chip
            return False

    def _apply_status_col_width_auto(self):
        """Co 50px nếu không có chip; nới 220px khi xuất hiện chip."""
        try:
            has_chip = self._any_status_chip_present()
            wide = int(getattr(self, "_status_w_wide", 220))
            compact = int(getattr(self, "_status_w_compact", 75))
            target = wide if has_chip else compact
            # Chỉ đổi khi cần để tránh nháy
            if self.table.columnWidth(4) != target:
                self.table.setColumnWidth(4, target)
        except Exception:
            pass


    def _set_row_status(self, soft_id: str, state: str, action_text: str = ""):
        sid = str(soft_id or "")
        row = self._row_by_id.get(sid)
        if row is None: 
            # vẫn lưu lại để lần sau fill_table hiển thị đúng
            self._status_by_id[sid] = state
            self._status_action_by_id[sid] = action_text
            _save_status_state(self._status_by_id)
            _save_status_action(self._status_action_by_id)
            return
        self.table.setCellWidget(row, 4, self._status_widget(state, action_text))
        self._status_by_id[sid] = state
        self._status_action_by_id[sid] = action_text
        _save_status_state(self._status_by_id)
        _save_status_action(self._status_action_by_id)


    # ---------- NEW: History helpers ----------
    def _set_time(self, sid: str, key: str, value: str):
        if key not in _TS_KEYS: return
        d = dict(self._ts_by_id.get(sid, {}))
        d[key] = value
        self._ts_by_id[sid] = d
        _save_time_state(self._ts_by_id)

    def _get_time(self, sid: str, key: str) -> str:
        return (self._ts_by_id.get(sid, {}) or {}).get(key, "") or ""

    def _refresh_history_labels(self, sid: str):
        # Khi chưa chọn gì → ẩn sạch
        if not sid:
            for k, v in (
                (self.tsInstallOkKey,   self.tsInstallOk),
                (self.tsReinstallOkKey, self.tsReinstallOk),
                (self.tsUninstallOkKey, self.tsUninstallOk),
                (self.tsUpdateAvailKey, self.tsUpdateAvail),
                (self.tsInstallFailKey, self.tsInstallFail),
                (self.tsReinstallFailKey, self.tsReinstallFail),
                (self.tsUninstallFailKey, self.tsUninstallFail),
            ):
                k.hide(); v.hide()
            if hasattr(self, "histCard") and self.histCard:
                self.histCard.hide()
            return

        # Lấy timestamp đang có
        t1 = self._get_time(sid, "install_ok")
        t2 = self._get_time(sid, "reinstall_ok")
        t3 = self._get_time(sid, "uninstall_ok")
        t4 = self._get_time(sid, "update_available")
        t5 = self._get_time(sid, "install_fail")
        t6 = self._get_time(sid, "reinstall_fail")
        t7 = self._get_time(sid, "uninstall_fail")

        # Ẩn tất cả 1/2/3/5/6/7 trước
        for k, v in (
            (self.tsInstallOkKey,   self.tsInstallOk),
            (self.tsReinstallOkKey, self.tsReinstallOk),
            (self.tsUninstallOkKey, self.tsUninstallOk),
            (self.tsInstallFailKey, self.tsInstallFail),
            (self.tsReinstallFailKey, self.tsReinstallFail),
            (self.tsUninstallFailKey, self.tsUninstallFail),
        ):
            k.hide(); v.hide()
            v.setProperty("tskind", ""); self._repolish(v)

        def _to_ms(s: str) -> int:
            if not s:
                return -1
            try:
                # ví dụ "13:58:28 30/10/2025"
                dt = datetime.strptime(s.strip(), "%H:%M:%S %d/%m/%Y")
                return int(dt.timestamp() * 1000)
            except Exception:
                return -1

        # gom các ứng viên (chỉ lấy những thẻ đang có time)
        candidates = []
        if t1: candidates.append(("install_ok",   t1, self.tsInstallOkKey,    self.tsInstallOk,    "✅"))
        if t2: candidates.append(("reinstall_ok", t2, self.tsReinstallOkKey,  self.tsReinstallOk,  "♻️"))
        if t3: candidates.append(("uninstall_ok", t3, self.tsUninstallOkKey,  self.tsUninstallOk,  "🗑️"))
        if t5: candidates.append(("install_fail", t5, self.tsInstallFailKey,  self.tsInstallFail,  "❌"))
        if t6: candidates.append(("reinstall_fail", t6, self.tsReinstallFailKey, self.tsReinstallFail, "❌"))
        if t7: candidates.append(("uninstall_fail", t7, self.tsUninstallFailKey, self.tsUninstallFail, "❌"))

        if candidates:
            # chọn ứng viên có thời điểm MỚI NHẤT
            best = max(candidates, key=lambda x: _to_ms(x[1]))
            key, tdisp, keyLbl, valLbl, icon = best
            keyLbl.show(); valLbl.show()
            valLbl.setText(f"{icon}  {tdisp}")
            valLbl.setProperty("tskind", key)
            self._repolish(valLbl)
        # nếu không có ứng viên nào thì giữ nguyên: không hiện thẻ kết quả

        # Dòng (4) luôn hiển thị
        self._apply_hist_row("update_available", self.tsUpdateAvailKey, self.tsUpdateAvail, t4)

        # Hiện card
        if hasattr(self, "histCard") and self.histCard:
            self.histCard.show()
            self.histCard.updateGeometry()
            self.histCard.repaint()

    def _clear_fail_mark(self, sid: str):
        """Xóa TẤT CẢ mốc fail của 1 app sau khi đã success."""
        d = dict(self._ts_by_id.get(sid, {}))
        changed = False
        for k in ("install_fail", "reinstall_fail", "uninstall_fail"):
            if d.get(k):
                d[k] = ""
                changed = True
        if changed:
            self._ts_by_id[sid] = d
            _save_time_state(self._ts_by_id)

    
    def _repolish(self, w: QtWidgets.QWidget):
        # Cập nhật style sau khi đổi dynamic property
        if not w: return
        st = w.style()
        st.unpolish(w); st.polish(w)
        w.update()

    def _apply_hist_row(self, kind: str, key_lbl: QtWidgets.QLabel,
                        val_lbl: QtWidgets.QLabel, ts_str: str):
        """
        kind: install_ok | reinstall_ok | uninstall_ok | update_available
        """
        if kind == "update_available":
            # Dòng 4: luôn show
            key_lbl.show()
            val_lbl.show()
            if ts_str:
                val_lbl.setText(f"⬆️  {ts_str}")
            else:
                val_lbl.setText("Chưa có bản cập nhật")
            val_lbl.setProperty("tskind", "update_available")
            self._repolish(val_lbl)
        else:
            # 3 dòng 1/2/3 sẽ do _refresh_history_labels quyết định show/hide
            key_lbl.hide()
            val_lbl.hide()
            val_lbl.setProperty("tskind", "")
            self._repolish(val_lbl)

    def _enforce_history_visibility(self, action: str, sid: str, success: bool):
        """
        Ép UI history theo action vừa chạy:
          - success=True:
              install  -> chỉ (1)
              reinstall-> chỉ (2)
              uninstall-> chỉ (3)
          - success=False:
              install  -> chỉ (5)
              reinstall-> chỉ (6)
              uninstall-> chỉ (7)
        Dòng (4) 'Có bản cập nhật' luôn hiển thị.
        """
        # Ẩn tất cả 1/2/3/5/6/7 trước
        for k, v in (
            (self.tsInstallOkKey,   self.tsInstallOk),
            (self.tsReinstallOkKey, self.tsReinstallOk),
            (self.tsUninstallOkKey, self.tsUninstallOk),
            (self.tsInstallFailKey, self.tsInstallFail),
            (self.tsReinstallFailKey, self.tsReinstallFail),
            (self.tsUninstallFailKey, self.tsUninstallFail),
        ):
            k.hide(); v.hide()
            v.setProperty("tskind", ""); self._repolish(v)

        # Lấy mốc thời gian hiện có
        t1 = self._get_time(sid, "install_ok")
        t2 = self._get_time(sid, "reinstall_ok")
        t3 = self._get_time(sid, "uninstall_ok")
        t4 = self._get_time(sid, "update_available")
        t5 = self._get_time(sid, "install_fail")
        t6 = self._get_time(sid, "reinstall_fail")
        t7 = self._get_time(sid, "uninstall_fail")

        # Chọn dòng để hiện
        if success:
            if action == "install" and t1:
                self.tsInstallOkKey.show(); self.tsInstallOk.show()
                self.tsInstallOk.setText(f"✅  {t1}")
                self.tsInstallOk.setProperty("tskind", "install_ok"); self._repolish(self.tsInstallOk)
            elif action == "reinstall" and t2:
                self.tsReinstallOkKey.show(); self.tsReinstallOk.show()
                self.tsReinstallOk.setText(f"♻️  {t2}")
                self.tsReinstallOk.setProperty("tskind", "reinstall_ok"); self._repolish(self.tsReinstallOk)
            elif action == "uninstall" and t3:
                self.tsUninstallOkKey.show(); self.tsUninstallOk.show()
                self.tsUninstallOk.setText(f"🗑️  {t3}")
                self.tsUninstallOk.setProperty("tskind", "uninstall_ok"); self._repolish(self.tsUninstallOk)
        else:
            if action == "install" and t5:
                self.tsInstallFailKey.show(); self.tsInstallFail.show()
                self.tsInstallFail.setText(f"❌  {t5}")
                self.tsInstallFail.setProperty("tskind", "install_fail"); self._repolish(self.tsInstallFail)
            elif action == "reinstall" and t6:
                self.tsReinstallFailKey.show(); self.tsReinstallFail.show()
                self.tsReinstallFail.setText(f"❌  {t6}")
                self.tsReinstallFail.setProperty("tskind", "reinstall_fail"); self._repolish(self.tsReinstallFail)
            elif action == "uninstall" and t7:
                self.tsUninstallFailKey.show(); self.tsUninstallFail.show()
                self.tsUninstallFail.setText(f"❌  {t7}")
                self.tsUninstallFail.setProperty("tskind", "uninstall_fail"); self._repolish(self.tsUninstallFail)

        # Dòng (4): luôn hiển thị
        self._apply_hist_row("update_available", self.tsUpdateAvailKey, self.tsUpdateAvail, t4)

        if hasattr(self, "histCard") and self.histCard:
            self.histCard.show()
            self.histCard.updateGeometry()
            self.histCard.repaint()
    # ---------- Misc ----------
    def _append_log(self, text):
        self.log.moveCursor(QtGui.QTextCursor.End)
        self.log.insertPlainText(text)
        self.log.moveCursor(QtGui.QTextCursor.End)

    def _stamp(self):
        return QtCore.QDateTime.currentDateTime().toString("HH:mm:ss dd/MM/yyyy")

    def _toast(self, msg, error=False):
        # Đang refresh: gom lại, cuối cùng show 1 lần
        if getattr(self, "_refreshing", False):
            self._aggregate_msgs.append(("error" if error else "info", str(msg)))
            return

        # Rate-limit: bỏ trùng lặp quá nhanh
        now = time.monotonic()
        if msg == getattr(self, "_last_toast_msg", "") and (now - getattr(self, "_last_toast_at", 0.0)) < 2.5:
            return
        self._last_toast_msg = msg
        self._last_toast_at = now

        # Thông báo thường: dùng status bar, không popup
        if not error:
            try:
                self.status.setText(str(msg))
            except Exception:
                pass
            return

        # Lỗi: cho phép modal để người dùng không bỏ sót (hiếm)
        m = QtWidgets.QMessageBox(self)
        m.setWindowTitle("Lỗi")
        m.setText(str(msg))
        m.setIcon(QtWidgets.QMessageBox.Warning)
        m.exec()


    def show_config(self):
        cfg = load_cfg()
        dlg = QtWidgets.QDialog(self); dlg.setWindowTitle("Cấu hình")
        dlg.resize(520, 180)
        lay = QtWidgets.QFormLayout(dlg); lay.setContentsMargins(16,16,16,16)
        server = QtWidgets.QLineEdit(cfg.get("server_url","")); server.setReadOnly(True)
        token  = QtWidgets.QLineEdit(cfg.get("token","")); token.setReadOnly(True)
        lay.addRow("Server URL", server); lay.addRow("Token", token)
        btn = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btn.rejected.connect(dlg.reject); lay.addRow(btn)
        dlg.exec()

    def load_menuagent(self):
        """
        Gọi /api/menuagent/tree lấy cây menu; dựng list folder cấp 1.
        Với mỗi folder: tải icon và gắn click mở file 'primary' (nếu có),
        nếu không có 'primary' thì chọn file đầu tiên có đuôi được inline.
        """
        tree = api_get_menuagent_tree()
        self._menuagent_tree = tree
        if not tree:
            return
        if not hasattr(self, "_menu_buttons"):
            self._menu_buttons = []

        # Kỳ vọng cấu trúc: {"type":"folder","name":"MenuAgent","path":"","children":[...]}
        children = tree.get("children", []) if isinstance(tree, dict) else []
        # Xóa các icon cũ (nếu refresh)
        lay = self._menu_side_layout
        # remove all except the last stretch
        for i in reversed(range(lay.count()-1)):
            item = lay.itemAt(i)
            w = item.widget()
            if w:
                w.setParent(None)

        # helper: chọn primary file trong 1 folder node
        INLINE_EXTS = ('.pdf','.html','.htm','.md','.txt','.json','.yaml','.yml',
                    '.png','.jpg','.jpeg','.webp','.svg', '.bat','.cmd','.ps1')
        def pick_primary(folder_node):
            # ưu tiên field primary nếu server có set
            prim = folder_node.get("primary")
            if prim: 
                return prim
            # fallback: tìm file có đuôi xem inline
            for ch in folder_node.get("children", []):
                if ch.get("type") == "file":
                    ext = os.path.splitext(ch.get("name",""))[1].lower()
                    if ext in INLINE_EXTS:
                        return ch.get("path")
            return None

        for node in children:
            if node.get("type") != "folder":
                continue
            folder = node.get("path") or node.get("name") or ""
            if not folder:
                continue
            icon = api_get_menuagent_icon(folder)
            btn = QtWidgets.QToolButton()
            btn.setIcon(icon)
            btn.setIconSize(QtCore.QSize(22, 22))             # icon 22px (sidebar spec)
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            btn.setCursor(QtGui.QCursor(QtCore.Qt.PointingHandCursor))
            btn.setFocusPolicy(QtCore.Qt.NoFocus)
            btn.setAutoRaise(True)
            btn.setCheckable(True)                             # dùng checked để hiển thị pill active
            btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            btn.setMinimumWidth(0)                        # không đẩy layout rộng ra
            btn.setIconSize(QtCore.QSize(22, 22))        # chuẩn 22px

            label = (node.get("name") or folder)
            btn.setProperty("label", label)                    # để show text khi expanded
            self._menu_buttons.append(btn)
            self._apply_sidebar_btn_style(btn)                 # icon-only ↔ text+icon theo trạng thái

            # (tuỳ chọn) có thể set checkable/checked để highlight mục đang mở
            # btn.setCheckable(True)

            btn.setCursor(QtCore.Qt.PointingHandCursor)
            btn.setAutoRaise(True)

            path = pick_primary(node)
            # Nếu không có file phù hợp thì disable nút
            if not path:
                btn.setEnabled(False)

            def _make_cb(f=folder, p=path, b=btn):
                def _go():
                    for x in self._menu_buttons:
                        if x is not b:
                            x.setChecked(False)
                    b.setChecked(True)
                    # Gọi hàm mở nội dung của bạn – GIỮ nguyên hàm hiện có
                    self.open_menuagent(f, p)      # hoặc self.open_menuagent_path(p) nếu bạn dùng hàm này
                return _go

            btn.clicked.connect(_make_cb())


            self._menu_side_layout.insertWidget(self._menu_side_layout.count()-1, btn)


    def open_menuagent(self, folder: str, file_path: str):
        """Mở nội dung NGAY trong app (không dùng popup)."""
        if not file_path:
            return
        url = build_menuagent_download_url(file_path)
        title = f"{folder} — {os.path.basename(file_path)}"
        # bật chế độ inline và nạp URL
        self._toggle_inline(True, url=url, title=title)


    def _build_inline_view(self):
        """
        Tạo viewer hiển thị nội dung inline và CHÈN ngay TRƯỚC statusCard
        để 'Đã tải danh mục' luôn nằm cuối màn hình.
        """
        self.inlineCard = GlassCard(self._canvas)
        lay = QtWidgets.QVBoxLayout(self.inlineCard)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        # Header inline
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.btnInlineBack = SoftButton("← Quay lại")
        self.btnInlineBack.clicked.connect(lambda: self._toggle_inline(False))
        self.lblInlineTitle = QtWidgets.QLabel("Xem nội dung")
        self.lblInlineTitle.setObjectName("detailTitle")
        v = QtWidgets.QVBoxLayout(); v.addWidget(self.lblInlineTitle)
        
        head.addWidget(self.btnInlineBack); head.addSpacing(8); head.addLayout(v); head.addStretch(1)
        
        lay.addLayout(head)

        # Web view
        _ensure_webengine()
        self.inlineWeb = QWebEngineView(self.inlineCard)
        prof = self.inlineWeb.page().profile()
        prof.setHttpCacheType(QWebEngineProfile.NoCache)
        prof.setHttpCacheMaximumSize(0)
        prof.clearHttpCache()
        s = self.inlineWeb.settings()
        s.setAttribute(QWebEngineSettings.PluginsEnabled, True)
        if hasattr(QWebEngineSettings, 'PdfViewerEnabled'):
            s.setAttribute(QWebEngineSettings.PdfViewerEnabled, True)
        # >>> THÊM: bắt sự kiện tải để làm status/spinner chạy
        self.inlineWeb.loadStarted.connect(
            lambda: self.set_busy(True, "Đang tải nội dung…")
        )
        self.inlineWeb.loadFinished.connect(
            lambda ok: self.set_busy(False, "Sẵn sàng")
        )
        lay.addWidget(self.inlineWeb, 1)

        # Chèn TRƯỚC statusCard trong layout chính
        H2 = self._canvas.layout()
        status_card = getattr(self, "statusCard", None)  # <<< dùng biến đã gán ở _build_ui
        if status_card is not None:
            idx = H2.indexOf(status_card)
            if idx >= 0:
                H2.insertWidget(idx, self.inlineCard)   # << CHÈN TRƯỚC STATUS
            else:
                H2.addWidget(self.inlineCard)
        else:
            H2.addWidget(self.inlineCard)

        self.inlineCard.hide()
    def _refresh_all(self):
        now = time.monotonic()
        # Debounce: bỏ click nếu cách lần trước < 800ms
        if now - getattr(self, "_last_refresh_click", 0.0) < 0.8:
            return
        self._last_refresh_click = now

        # Throttle: đang làm rồi thì bỏ qua
        if getattr(self, "_refreshing", False):
            return

        self._refreshing = True
        self._aggregate_msgs = []  # reset buffer gom thông báo

        if getattr(self, "btnRefresh", None):
            self.btnRefresh.setEnabled(False)

        self.set_busy(True, "Đang làm mới…")
        QtCore.QTimer.singleShot(0, self._refresh_all_work)  # đẩy công việc ra event loop

    def _refresh_all_work(self):
        errors = []
        try:
            # 1) bảng danh mục
            try:
                self.load_catalog()
            except Exception as e:
                errors.append(f"load_catalog: {e}")
                print("[refresh_all] load_catalog:", e)

            # 2) menu/sidebar
            try:
                self.load_menuagent()
            except Exception as e:
                errors.append(f"load_menuagent: {e}")
                print("[refresh_all] load_menuagent:", e)

            # 3) nếu đang mở inline → hiển thị nội dung mới nhất cùng folder
            if getattr(self, "inlineCard", None) and self.inlineCard.isVisible():
                if hasattr(self, "_inline_refresh_latest"):
                    self._inline_refresh_latest()
                elif hasattr(self, "_inline_refresh"):
                    self._inline_refresh()
        finally:
            # Tắt busy, bật lại nút, kết thúc in-flight
            self.set_busy(False, "Sẵn sàng")
            if getattr(self, "btnRefresh", None):
                self.btnRefresh.setEnabled(True)

            # merge các toast đã buffer trong lúc refresh
            if self._aggregate_msgs:
                errs = [m for (t, m) in self._aggregate_msgs if t == "error"]
                # infos = [m for (t, m) in self._aggregate_msgs if t == "info"]  # nếu cần dùng
                errors.extend(errs)
                self._aggregate_msgs.clear()

            # Hiển thị 1 thông báo tổng hợp (status bar), không popup
            self._show_refresh_summary(errors)
            self._notify("Đã làm mới", kind="info" if not errors else "error")
            self._refreshing = False
            


    def _show_refresh_summary(self, errors):
        if errors:
            self.status.setText(f"Làm mới xong với {len(errors)} lỗi.")
            for i, e in enumerate(errors, 1):
                print(f"[refresh_summary] {i}. {e}")
        else:
            self.status.setText("Làm mới xong.")


    def _inline_refresh_latest(self):
        """
        Sau khi load_menuagent() xong:
        - Lấy folder hiện tại từ self._inline_file_path
        - Tìm file MỚI NHẤT trong folder (nếu file đang xem không còn)
        - Xin URL mới (cache-bust) và nạp lại ngay
        """
        fp_cur = (getattr(self, "_inline_file_path", "") or "").strip()
        if not fp_cur or "/" not in fp_cur:
            return
        folder = fp_cur.split("/", 1)[0].strip()
        print("[INLINE] folder:", folder, "| current:", fp_cur)

        # Lấy tree mới nhất từ load_menuagent() (bạn có thể đã set self._menuagent_tree trong load_menuagent)
        tree = getattr(self, "_menuagent_tree", None)
        files = []

        # Kỳ vọng tree dạng list[ { "folder": "X", "files": [...] }, ... ]
        if isinstance(tree, list):
            for node in tree:
                try:
                    if str(node.get("folder", "")) != folder:
                        continue
                    for f in (node.get("files") or []):
                        if isinstance(f, str):
                            files.append(f if "/" in f else f"{folder}/{f}")
                        elif isinstance(f, dict):
                            p = f.get("path") or f.get("name") or ""
                            if p:
                                files.append(p if "/" in p else f"{folder}/{p}")
                except Exception:
                    pass

        # Chọn target:
        # - Nếu file hiện tại còn trong danh sách -> giữ nguyên
        # - Nếu không còn -> chọn phần tử CUỐI (đa số backend trả cũ→mới, phần tử cuối là mới nhất)
        fp_target = fp_cur if (fp_cur in files or not files) else files[-1]
        changed = (fp_target != fp_cur)
        if changed:
            self._inline_file_path = fp_target
            # cập nhật _inline_is_image nếu đổi đuôi
            lower = fp_target.lower()
            self._inline_is_image = lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"))
            try:
                self.lblInlineTitle.setText(f"{folder} — {os.path.basename(fp_target)}")
            except Exception:
                pass
            print("[INLINE] switched to newest:", fp_target)

        # Xin URL mới cho target + cache-bust để ép QWebEngine tải bản mới
        try:
            base_url = build_menuagent_download_url(fp_target)
        except Exception:
            base_url = build_menuagent_download_url(fp_cur)

        import time as _t
        if "?" in base_url:
            base, q = base_url.split("?", 1)
            parts = [p for p in q.split("&") if p and not p.startswith("_t=")]
            parts.append(f"_t={int(_t.time())}")
            url = f"{base}?{'&'.join(parts)}"
        else:
            url = f"{base_url}?_t={int(_t.time())}"

        # Clear cache WebEngine cho chắc
        try:
            prof = self.inlineWeb.page().profile()
            prof.setHttpCacheType(QWebEngineProfile.NoCache)
            prof.setHttpCacheMaximumSize(0)
            prof.clearHttpCache()
        except Exception:
            pass

        # Nạp lại viewer inline
        try:
            self.set_busy(True, "Đang tải nội dung…")
        except Exception:
            pass

        self.inlineWeb.setUrl(QtCore.QUrl("about:blank"))
        if getattr(self, "_inline_is_image", False):
            html = f"""<!doctype html><meta charset="utf-8">
    <style>
    html,body{{height:100%;margin:0;background:#0b0f19}}
    .wrap{{height:100%;display:flex;align-items:center;justify-content:center}}
    img{{max-width:100%;max-height:100%;object-fit:contain;display:block}}
    </style>
    <div class="wrap"><img src="{url}"></div>"""
            self.inlineWeb.setHtml(html, QtCore.QUrl(base_url))
        else:
            QtCore.QTimer.singleShot(0, lambda: self.inlineWeb.setUrl(QtCore.QUrl(url)))

        try:
            self.set_busy(False, "Sẵn sàng")
        except Exception:
            pass


    def _toggle_inline(self, on: bool, url: str = None, title: str = ""):
        """
        Bật/tắt chế độ inline.
        - on=True: ẩn Topbar (tiêu đề + search + Làm mới), ẩn KPI & splitter; hiện inlineCard.
        - on=False: khôi phục mọi thứ.
        """
        # 1) Ẩn/hiện TOPBAR bằng tham chiếu trực tiếp
        topbar_card = getattr(self, "topbarCard", None)   # <<< dùng self.topbarCard
        if topbar_card is not None:
            topbar_card.setVisible(not on)

        # 2) Ẩn/hiện KPI
        for w in (getattr(self, "k1", None), getattr(self, "k2", None),
                getattr(self, "k3", None), getattr(self, "k4", None)):
            if w is not None:
                w.setVisible(not on)

        # 3) Ẩn/hiện bảng + detail (splitter)
        if hasattr(self, "split") and self.split:
            self.split.setVisible(not on)

        # 4) Status card: LUÔN hiện (nằm cuối vì inlineCard đã chèn TRƯỚC nó)
        status_card = getattr(self, "statusCard", None)
        if status_card is not None:
            status_card.setVisible(True)

        # 5) Hiện/ẩn viewer inline + nạp URL
        self.inlineCard.setVisible(on)
        if on:
            self.lblInlineTitle.setText(title or "Xem nội dung")
            self.inlineWeb.setUrl(QtCore.QUrl("about:blank"))
            if url:
                QtCore.QTimer.singleShot(0, lambda: self.inlineWeb.load(QtCore.QUrl(url)))

APP_KEY = f"SelfServiceAgentGUI_{os.environ.get('USERNAME','DEFAULT')}"

def _notify_running_instance(app_key: str) -> bool:
    """Gửi lệnh ACTIVATE tới instance đang chạy (nếu có)."""
    try:
        sock = QtNetwork.QLocalSocket()
        sock.connectToServer(app_key)
        if sock.waitForConnected(150):
            sock.write(b"ACTIVATE")
            sock.flush()
            sock.waitForBytesWritten(150)
            sock.disconnectFromServer()
            return True
    except Exception:
        pass
    return False

def _listen_activation(app_key: str, window):
    """Tạo server nhận lệnh ACTIVATE; khi nhận sẽ đưa cửa sổ ra trước."""
    server = QtNetwork.QLocalServer(window)

    # Dọn server cũ bị treo (nếu có)
    if not server.listen(app_key):
        try:
            QtNetwork.QLocalServer.removeServer(app_key)
        except Exception:
            pass
        server.listen(app_key)

    def _on_new_conn():
        s = server.nextPendingConnection()
        if not s:
            return
        def _on_ready():
            try:
                data = bytes(s.readAll()).decode("utf-8", "ignore").strip()
                if data.startswith("ACTIVATE"):
                    _bring_to_front(window)
            finally:
                s.disconnectFromServer()
                s.deleteLater()
        s.readyRead.connect(_on_ready)

    server.newConnection.connect(_on_new_conn)

def _bring_to_front(w):
    """Đưa cửa sổ đang chạy ra trước (khôi phục khi minimize)."""
    try:
        w.show()
        if w.isMinimized():
            w.showNormal()
        # Trình tự này ổn trên Windows
        w.raise_()
        w.activateWindow()
        # Tăng lực một chút với Win32 nếu có pywin32 (không bắt buộc)
        try:
            import win32gui, win32con
            hwnd = int(w.winId())
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
    except Exception:
        pass

# ================= main =================
if __name__ == "__main__":
    # High DPI (giữ logic hiện tại của bạn nếu khác)
    try:
        QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            
        )
    except Exception:
        QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling)
        QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps)

    app = QtWidgets.QApplication(sys.argv)

    # --- Single-instance lock ---
    temp_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
    lock_path = os.path.join(temp_dir, f"{APP_KEY}.lock")
    lockfile = QLockFile(lock_path)

    # Nếu không lock được, thử dọn stale rồi thử lại
    if not lockfile.tryLock(1):
        try:
            lockfile.removeStaleLock()
        except Exception:
            pass
        # Không lock được nữa => đã có instance khác → gửi ACTIVATE và thoát
        if not lockfile.tryLock(1):
            _notify_running_instance(APP_KEY)
            sys.exit(0)

    # --- Chạy app chính ---
    w = MainWindow()
    w.show()

    # Bật kênh nhận ACTIVATE để khi user mở lại app → chỉ kích hoạt cửa sổ hiện có
    _listen_activation(APP_KEY, w)

    # Event loop
    rc = app.exec()

    # Nhả lock khi thoát
    try:
        lockfile.unlock()
    except Exception:
        pass
    sys.exit(rc)

