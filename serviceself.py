import os, sys, time, json, subprocess, glob
from functools import wraps
from flask import Flask, request, jsonify
import requests
import pythoncom, win32com.client
import threading
# ---------- Paths & Config ----------
DATA_DIR  = r"C:\Users\Public"
LOG_DIR   = os.path.join(DATA_DIR, "logs")
SOFT_FILE = os.path.join(DATA_DIR, "softwares.json")
CONF_FILE = os.path.join(DATA_DIR, "config.json")
os.makedirs(LOG_DIR, exist_ok=True)
_LOG_LOCK = threading.Lock()

DEFAULT_CONFIG = {
    "token": "please-change-this",
    "shortcut_name": "SelfService Portal.lnk",
    "gui_path": "",
    "icon_path": "",
    "server_url": "http://127.0.0.1:5050"
}

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONF_FILE):
        try:
            with open(CONF_FILE, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            append_log(f"[WARN] Failed to load config.json: {e}")
    return cfg

CONFIG = load_config()
TOKEN = CONFIG.get("token", DEFAULT_CONFIG["token"])
SERVER_URL = CONFIG.get("server_url", DEFAULT_CONFIG["server_url"]).rstrip("/")

# ---------- Helpers ----------
def append_log(msg, fname="service.log"):
    """Ghi log thread-safe để tránh chồng chéo khi waitress chạy đa luồng."""
    path = os.path.join(LOG_DIR, fname)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{threading.current_thread().name}] {msg}\n"
    try:
        with _LOG_LOCK:  # khóa trong lúc ghi
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        # Không làm chết service nếu lỗi I/O
        try:
            print(f"[LOG ERROR] cannot write to {path}: {line.strip()}")
        except Exception:
            pass


def safe_hostname():
    import socket
    try:
        hn = socket.gethostname().strip()
        return hn if hn else "unknown"
    except Exception:
        return "unknown"

def api_get(path, **kwargs):
    cfg = load_config()
    url = f"{cfg['server_url'].rstrip('/')}{path}"
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {cfg['token']}"
    timeout = kwargs.pop("timeout", 10)
    try:
        r = requests.get(url, headers=headers, timeout=timeout, **kwargs)
        r.raise_for_status()
        return r
    except requests.exceptions.HTTPError as e:
        body = getattr(e.response, "text", "") if hasattr(e, "response") else ""
        code = getattr(e.response, "status_code", "?")
        append_log(f"[API][GET][HTTP {code}] {url} -> {e} | body={body[:500]}")
        raise
    except requests.exceptions.RequestException as e:
        append_log(f"[API][GET][NETERR] {url} -> {e}")
        raise


def api_post(path, data=None, **kwargs):
    cfg = load_config()
    url = f"{cfg['server_url'].rstrip('/')}{path}"
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {cfg['token']}"
    timeout = kwargs.pop("timeout", 10)
    try:
        r = requests.post(url, json=data, headers=headers, timeout=timeout, **kwargs)
        r.raise_for_status()
        return r
    except requests.exceptions.HTTPError as e:
        body = getattr(e.response, "text", "") if hasattr(e, "response") else ""
        code = getattr(e.response, "status_code", "?")
        append_log(f"[API][POST][HTTP {code}] {url} -> {e} | body={body[:500]}")
        raise
    except requests.exceptions.RequestException as e:
        append_log(f"[API][POST][NETERR] {url} -> {e}")
        raise


def load_catalog():
    try:
        r = api_get("/api/softwares", timeout=10)
        r.raise_for_status()
        data = r.json()
        append_log(f"Loaded catalog from server, count={len(data)}")
        return data
    except Exception as e:
        append_log(f"Failed to load catalog from server: {e}")

    if os.path.exists(SOFT_FILE):
        try:
            data = json.load(open(SOFT_FILE, "r", encoding="utf-8"))
            append_log(f"Loaded local catalog {SOFT_FILE}, count={len(data)}")
            return data
        except Exception as e2:
            append_log(f"Failed to load local catalog: {e2}")
    return []

def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        cfg = load_config()
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return jsonify({"error": "not allowed"}), 403
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({"error": "auth required"}), 403
        if auth.split(" ", 1)[1].strip() != cfg["token"]:
            return jsonify({"error": "invalid token"}), 403
        return f(*args, **kwargs)
    return wrapper

# ---------- Shortcut Helper ----------
def create_shortcut(name, target, icon=None):
    try:
        desktop = r"C:\Users\Public\Desktop"
        os.makedirs(desktop, exist_ok=True)
        shortcut_path = os.path.join(desktop, name)

        if os.path.exists(shortcut_path):
            os.remove(shortcut_path)

        pythoncom.CoInitialize()
        shell = win32com.client.Dispatch("WScript.Shell")
        sc = shell.CreateShortCut(shortcut_path)
        sc.Targetpath = target
        sc.WorkingDirectory = os.path.dirname(target)
        if icon and os.path.exists(icon):
            sc.IconLocation = icon
        sc.save()
        append_log(f"[OK] Created shortcut: {shortcut_path}")
    except Exception as e:
        import traceback
        append_log(f"[ERROR] Failed to create shortcut: {e}")
        append_log(traceback.format_exc())

# ---------- Flask App ----------
app = Flask(__name__)

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})

@app.route("/run", methods=["POST"])
@require_auth
def run_cmd():
    body = request.get_json() or {}
    soft_id = body.get("soft_id")
    action  = body.get("action")

    if not soft_id or action not in ("install", "uninstall"):
        return jsonify({"status": "error", "message": "bad request"}), 400

    catalog = load_catalog()
    sw = next((s for s in catalog if s.get("id") == soft_id), None)
    if not sw:
        available = [s.get("id") for s in catalog]
        return jsonify({
            "status": "error",
            "message": f"software not found: {soft_id}",
            "available": available
        }), 404

    cmd = sw.get("install_cmd") if action == "install" else sw.get("uninstall_cmd")
    if not cmd:
        return jsonify({"status": "error", "message": "no cmd defined"}), 400

    log_file = os.path.join(LOG_DIR, f"{soft_id}_{action}_{int(time.time())}.log")
    append_log(f"Start {soft_id} {action}", fname=os.path.basename(log_file))

    started_at = time.time()
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        ec = proc.returncode
        out, err = proc.stdout or "", proc.stderr or ""

        with open(log_file, "w", encoding="utf-8") as f:
            f.write(
                "CMD:\n" + cmd +
                "\n\nEXIT:\n" + str(ec) +
                "\n\nSTDOUT:\n" + out +
                "\n\nSTDERR:\n" + err + "\n"
            )
        append_log(f"Finish {soft_id} exit={ec}", fname=os.path.basename(log_file))

        try:
            payload = {
                "hostname": safe_hostname(),
                "soft_id": soft_id,
                "action": action,
                "status": "done" if ec == 0 else "error",
                "log": out + ("\n" + err if err else ""),
                "started_at": started_at,
                "finished_at": time.time(),
                "exit_code": ec,
                "version": sw.get("version", ""),
            }
            append_log(f"[REPORT][PAYLOAD] {json.dumps(payload, ensure_ascii=False)}",
                       fname=os.path.basename(log_file))

            r = api_post("/api/report", payload, timeout=5)
            append_log(f"[REPORT][RESPONSE] {r.status_code} {r.text}",
                       fname=os.path.basename(log_file))

        except requests.exceptions.HTTPError as e2:
            code = getattr(e2.response, "status_code", "?")
            body = getattr(e2.response, "text", "")
            append_log(f"[REPORT][HTTP {code}] {e2} | body={body[:500]}",
                       fname=os.path.basename(log_file))
        except requests.exceptions.RequestException as e2:
            append_log(f"[REPORT][NETERR] {e2}", fname=os.path.basename(log_file))
        except Exception as e2:
            append_log(f"[REPORT][ERROR] {e2}", fname=os.path.basename(log_file))


        # --- CLEANUP: delete cached installers under C:\Temp after successful UNINSTALL ---
        if action == "uninstall" and ec == 0:
            try:
                removed = []
                # Cho phép cấu hình tuỳ chọn từ catalog (nếu có), ví dụ 'cleanup_globs': ["C:\\Temp\\*Forticlient*"]
                patterns = list(sw.get("cleanup_globs") or [])

                # Fallback patterns dựa vào id / name / version
                patterns.append(rf"C:\Temp\*{soft_id}*")
                nm = (sw.get("name") or "").strip()
                if nm:
                    patterns.append(rf"C:\Temp\*{nm}*")
                ver = (sw.get("version") or "").strip()
                if ver:
                    patterns.append(rf"C:\Temp\*{ver}*")

                # Khử trùng lặp, giữ thứ tự
                seen = set()
                patterns = [p for p in patterns if not (p in seen or seen.add(p))]

                for pat in patterns:
                    for p in glob.glob(pat):
                        try:
                            if os.path.isfile(p):
                                os.remove(p)
                                removed.append(p)
                        except Exception:
                            pass

                if removed:
                    append_log(f"[CLEANUP] Removed from C:\\Temp: {removed}", fname=os.path.basename(log_file))
            except Exception as _e:
                append_log(f"[CLEANUP][ERROR] {_e}", fname=os.path.basename(log_file))

        return jsonify({"status": "ok", "soft_id": soft_id, "action": action,
                        "exit_code": ec, "stdout": out, "stderr": err})

    except Exception as e:
        append_log(f"Exception {soft_id}: {e}", fname=os.path.basename(log_file))
        return jsonify({"status": "error", "soft_id": soft_id, "action": action, "message": str(e)}), 500

# ---------- Main ----------
def main():
    from waitress import serve
    append_log("SelfService agent starting...")

    cfg = load_config()
    gui_path = cfg.get("gui_path", "")
    if gui_path and os.path.exists(gui_path):
        create_shortcut(cfg.get("shortcut_name", "SelfService Portal.lnk"),
                        gui_path,
                        cfg.get("icon_path", ""))
    elif not gui_path:
        append_log("[WARN] gui_path not set in config.json")
    else:
        append_log(f"[ERROR] gui_path not found: {gui_path}")

    serve(app, host="127.0.0.1", port=8765)

if __name__ == "__main__":
    main()
