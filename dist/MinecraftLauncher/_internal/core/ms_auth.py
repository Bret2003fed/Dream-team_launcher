import json
import secrets
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
import minecraft_launcher_lib
from PyQt5.QtCore import QThread, pyqtSignal

# Встав сюди свій Application (client) ID з Microsoft Entra ID (Azure Portal)
MS_CLIENT_ID = "ВСТАВ_СВІЙ_CLIENT_ID_З_AZURE"
MS_REDIRECT_URI = "http://127.0.0.1:8400/callback"
KEYRING_SERVICE = "CustomMinecraftLauncher_MSAuth"


def save_ms_tokens(uuid_str: str, access_token: str, refresh_token: str) -> None:
    """Зберігає токени в системне зашифроване сховище Windows Credential Manager."""
    payload = json.dumps({
        "access_token": access_token,
        "refresh_token": refresh_token,
    })
    try:
        import keyring
        keyring.set_password(KEYRING_SERVICE, uuid_str, payload)
    except Exception:
        pass


def load_ms_tokens(uuid_str: str) -> dict:
    """Зчитує токени з системного сховища."""
    try:
        import keyring
        raw = keyring.get_password(KEYRING_SERVICE, uuid_str)
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return {}


def delete_ms_tokens(uuid_str: str) -> None:
    """Видаляє токени при видаленні Microsoft-акаунту з лаунчера."""
    try:
        import keyring
        keyring.delete_password(KEYRING_SERVICE, uuid_str)
    except Exception:
        pass


def refresh_ms_session(uuid_str: str) -> dict:
    """
    Оновлює сесію перед запуском гри.
    Повертає словник з актуальними name, id (uuid) та access_token.
    """
    tokens = load_ms_tokens(uuid_str)
    refresh_tok = tokens.get("refresh_token", "")
    if not refresh_tok:
        raise RuntimeError("Токен сесії Microsoft не знайдено. Увійдіть в акаунт заново.")

    login_data = minecraft_launcher_lib.microsoft_account.complete_refresh(
        client_id=MS_CLIENT_ID,
        client_secret=None,
        redirect_uri=MS_REDIRECT_URI,
        refresh_token=refresh_tok,
    )
    save_ms_tokens(
        uuid_str=login_data["id"],
        access_token=login_data["access_token"],
        refresh_token=login_data.get("refresh_token", refresh_tok),
    )
    return login_data


class MicrosoftLoginWorker(QThread):
    """Фоновий потік для безпечного входу через браузер із локальним перехопленням коду."""

    status_changed = pyqtSignal(str)
    login_finished = pyqtSignal(bool, str, dict)  # success, message, account_dict

    def __init__(self):
        super().__init__()
        self._cancelled = False
        self._httpd: HTTPServer | None = None

    def cancel(self):
        self._cancelled = True
        if self._httpd is not None:
            threading.Thread(target=self._httpd.shutdown, daemon=True).start()

    def run(self):
        if not MS_CLIENT_ID or "ВСТАВ_СВІЙ" in MS_CLIENT_ID:
            self.login_finished.emit(
                False,
                "Не вказано MS_CLIENT_ID у файлі core/ms_auth.py.",
                {},
            )
            return

        try:
            login_url, state, code_verifier = (
                minecraft_launcher_lib.microsoft_account.get_secure_login_data(
                    client_id=MS_CLIENT_ID,
                    redirect_uri=MS_REDIRECT_URI,
                )
            )

            auth_result = {"code": "", "error": ""}
            done_event = threading.Event()

            class OAuthCallbackHandler(BaseHTTPRequestHandler):
                def do_GET(self):
                    parsed = urllib.parse.urlparse(self.path)
                    if parsed.path != "/callback":
                        self.send_response(404)
                        self.end_headers()
                        return

                    params = urllib.parse.parse_qs(parsed.query)
                    recv_state = params.get("state", [""])[0]
                    code = params.get("code", [""])[0]
                    err = params.get("error_description", params.get("error", [""]))[0]

                    if recv_state != state:
                        auth_result["error"] = "Помилка безпеки: не збігається OAuth state."
                    elif err:
                        auth_result["error"] = f"Microsoft відхилив вхід: {err}"
                    elif code:
                        auth_result["code"] = code
                    else:
                        auth_result["error"] = "Не отримано код авторизації."

                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    html = (
                        "<html><body style='background:#090d16;color:#f1f5f9;font-family:sans-serif;"
                        "display:flex;align-items:center;justify-content:center;height:100vh;'>"
                        "<div style='text-align:center;padding:30px;border:1px solid #38bdf8;border-radius:14px;'>"
                        "<h2>Авторизацію завершено!</h2>"
                        "<p>Можете закрити цю вкладку та повернутися до лаунчера.</p>"
                        "</div></body></html>"
                    )
                    self.wfile.write(html.encode("utf-8"))
                    done_event.set()

                def log_message(self, format, *args):
                    pass

            self._httpd = HTTPServer(("127.0.0.1", 8400), OAuthCallbackHandler)
            self._httpd.timeout = 1.0

            self.status_changed.emit("Відкриття сторінки входу Microsoft у браузері...")
            webbrowser.open(login_url)
            self.status_changed.emit("Очікування підтвердження входу в браузері...")

            # Очікуємо відповідь до 3 хвилин
            for _ in range(180):
                if self._cancelled or done_event.is_set():
                    break
                self._httpd.handle_request()

            self._httpd.server_close()
            self._httpd = None

            if self._cancelled:
                self.login_finished.emit(False, "Авторизацію скасовано.", {})
                return

            if auth_result["error"]:
                self.login_finished.emit(False, auth_result["error"], {})
                return

            if not auth_result["code"]:
                self.login_finished.emit(False, "Час очікування входу вичерпано.", {})
                return

            self.status_changed.emit("Отримання профілю Xbox Live та Minecraft...")
            login_data = minecraft_launcher_lib.microsoft_account.complete_login(
                client_id=MS_CLIENT_ID,
                client_secret=None,
                redirect_uri=MS_REDIRECT_URI,
                auth_code=auth_result["code"],
                code_verifier=code_verifier,
            )

            mc_uuid = login_data["id"]
            mc_name = login_data["name"]
            save_ms_tokens(
                uuid_str=mc_uuid,
                access_token=login_data["access_token"],
                refresh_token=login_data.get("refresh_token", ""),
            )

            account_entry = {
                "username": mc_name,
                "uuid": mc_uuid,
                "type": "microsoft",
                "skin_path": "",
            }
            self.login_finished.emit(True, f"Успішний вхід як {mc_name}!", account_entry)

        except Exception as exc:
            self.login_finished.emit(False, f"Помилка авторизації Microsoft: {exc}", {})