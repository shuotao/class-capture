#!/usr/bin/env python3
"""OBS WebSocket v5 控制腳本（Mac / Linux 通用，預設 ws://127.0.0.1:4455）。

相依套件（Python 標準函式庫 + websocket-client）：
    pip install websocket-client

環境變數：
    OBS_WS_PASSWORD   OBS WebSocket 伺服器密碼（啟用驗證時必填，切勿寫死於程式中）
    OBS_WS_URL        WebSocket 位址（選填，預設 ws://127.0.0.1:4455）

Mac 上 OBS 場景設定建議（免裝 BlackHole 虛擬音訊）：
    1. 開啟 OBS Studio → 建立場景（例如「Meet」或「ClassCapture」）。
    2. 在「來源」新增「macOS 螢幕擷取（macOS Screen Capture）」：
       - 擷取方法選「顯示器擷取」或指定會議視窗（例如 Chrome / Zoom）。
       - 若該來源已包含系統/應用程式音訊，可直接使用；或另行新增下方音訊來源。
    3. （建議）新增「應用程式音訊擷取（Application Audio Capture / macOS Audio Capture）」：
       - 選取會議軟體（Google Chrome、Zoom 等），只錄會議聲音、不錄到其他通知音效。
       - 若需同時錄自己的麥克風，再加一個「音訊輸入擷取」。
    4. OBS →「工具」→「WebSocket 伺服器設定」→ 勾選「啟用 WebSocket 伺服器」，
       連接埠維持 4455，設定密碼並記下，執行前 export OBS_WS_PASSWORD="你的密碼"。

使用範例：
    export OBS_WS_PASSWORD="your-obs-password"

    # 查看 OBS 與錄影狀態
    python3 scripts/obs_control.py status

    # 列出所有場景 / 切換場景
    python3 scripts/obs_control.py scene
    python3 scripts/obs_control.py scene "ClassCapture"

    # 開始錄影並指定輸出檔名（副檔名由 OBS 輸出設定決定，會自動去除重複副檔名）
    python3 scripts/obs_control.py start --output lecture_01
    python3 scripts/obs_control.py start -o /path/to/runs/run1/lecture_01.mp4 --scene "ClassCapture"

    # 停止錄影（印出實際存檔路徑）
    python3 scripts/obs_control.py stop
"""

import argparse
import base64
import hashlib
import json
import os
import sys
import uuid

DEFAULT_WS_URL = "ws://127.0.0.1:4455"
KNOWN_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm"}


class ObsError(Exception):
    """OBS WebSocket 操作錯誤。"""


class ObsRequestError(ObsError):
    """OBS WebSocket RPC 回傳失敗。"""

    def __init__(self, request_type: str, code: int, comment: str = ""):
        self.request_type = request_type
        self.code = code
        self.comment = comment
        detail = f" ({comment})" if comment else ""
        super().__init__(f"{request_type} 失敗，錯誤碼 {code}{detail}")


class ObsWebSocketClient:
    """OBS WebSocket v5 精簡同步客戶端（Op 0/1/2/6/7）。"""

    def __init__(self, url: str, password: str = "", timeout: float = 15.0):
        self.url = url
        self.password = password
        self.timeout = timeout
        self._ws = None
        self._ws_mod = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    @staticmethod
    def _compute_auth(password: str, salt: str, challenge: str) -> str:
        secret_hash = hashlib.sha256((password + salt).encode("utf-8")).digest()
        secret_b64 = base64.b64encode(secret_hash).decode("ascii")
        auth_hash = hashlib.sha256((secret_b64 + challenge).encode("utf-8")).digest()
        return base64.b64encode(auth_hash).decode("ascii")

    def _recv_json(self) -> dict:
        raw = self._ws.recv()
        if not raw:
            raise ObsError("OBS WebSocket 連線已關閉（可能密碼錯誤或伺服器中斷連線）")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ObsError(f"收到無效 JSON 回應: {exc}") from exc

    def _send_json(self, payload: dict) -> None:
        self._ws.send(json.dumps(payload, ensure_ascii=False))

    def connect(self) -> None:
        try:
            import websocket  # type: ignore
        except ImportError as exc:
            raise ObsError(
                "找不到 websocket-client 套件，請先執行：\n"
                "    pip install websocket-client"
            ) from exc

        self._ws_mod = websocket
        try:
            self._ws = websocket.create_connection(self.url, timeout=self.timeout)
        except Exception as exc:
            raise ObsError(
                f"無法連線至 OBS WebSocket ({self.url}): {exc}\n"
                "請確認 OBS 已開啟，且「工具 → WebSocket 伺服器設定」已啟用。"
            ) from exc

        try:
            hello = self._recv_json()
        except websocket.WebSocketException as exc:
            raise ObsError(f"接收 OBS Hello 訊息失敗: {exc}") from exc

        if hello.get("op") != 0:
            raise ObsError(f"預期收到 Hello (op=0)，實際收到 op={hello.get('op')}")

        hello_data = hello.get("d", {})
        rpc_version = hello_data.get("rpcVersion", 1)
        identify_data: dict = {
            "rpcVersion": rpc_version,
            "eventSubscriptions": 0,
        }

        auth_info = hello_data.get("authentication")
        if auth_info:
            if not self.password:
                raise ObsError(
                    "OBS WebSocket 已啟用密碼驗證，但未設定環境變數 OBS_WS_PASSWORD。\n"
                    "請先執行：export OBS_WS_PASSWORD=\"你的密碼\""
                )
            identify_data["authentication"] = self._compute_auth(
                self.password,
                auth_info["salt"],
                auth_info["challenge"],
            )

        self._send_json({"op": 1, "d": identify_data})

        try:
            identified = self._recv_json()
        except websocket.WebSocketException as exc:
            raise ObsError(f"OBS 驗證失敗或連線中斷（請檢查 OBS_WS_PASSWORD）: {exc}") from exc

        if identified.get("op") != 2:
            raise ObsError(
                f"預期收到 Identified (op=2)，實際收到 op={identified.get('op')}"
            )

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    def call(self, request_type: str, request_data: dict | None = None) -> dict:
        if self._ws is None:
            raise ObsError("尚未建立 WebSocket 連線")

        request_id = uuid.uuid4().hex
        d: dict = {
            "requestType": request_type,
            "requestId": request_id,
        }
        if request_data is not None:
            d["requestData"] = request_data

        self._send_json({"op": 6, "d": d})

        while True:
            try:
                msg = self._recv_json()
            except self._ws_mod.WebSocketException as exc:
                raise ObsError(f"等待 {request_type} 回應時連線中斷: {exc}") from exc

            op = msg.get("op")
            if op == 5:
                # 忽略非同步事件（若有）
                continue
            if op != 7:
                continue

            resp_d = msg.get("d", {})
            if resp_d.get("requestId") != request_id:
                continue

            status = resp_d.get("requestStatus", {})
            if not status.get("result", False):
                raise ObsRequestError(
                    request_type,
                    status.get("code", -1),
                    status.get("comment", ""),
                )
            return resp_d.get("responseData") or {}


def _normalize_output_target(output: str) -> tuple[str | None, str]:
    """拆解輸出路徑，回傳 (目錄或 None, 去除已知影片副檔名後的檔名樣板)。"""
    directory = os.path.dirname(output)
    filename = os.path.basename(output)
    stem, ext = os.path.splitext(filename)
    if ext.lower() in KNOWN_VIDEO_EXTS and stem:
        filename = stem
    if not filename:
        raise ObsError(f"無效的輸出檔名: {output!r}")
    abs_dir = os.path.abspath(directory) if directory else None
    return abs_dir, filename


def cmd_status(client: ObsWebSocketClient, args: argparse.Namespace) -> dict:
    version = client.call("GetVersion")
    rec = client.call("GetRecordStatus")
    scene_info = client.call("GetCurrentProgramScene")
    rec_dir = client.call("GetRecordDirectory")

    current_scene = (
        scene_info.get("currentProgramSceneName")
        or scene_info.get("sceneName")
        or ""
    )

    result = {
        "obsVersion": version.get("obsVersion", ""),
        "obsWebSocketVersion": version.get("obsWebSocketVersion", ""),
        "platform": version.get("platform", ""),
        "currentScene": current_scene,
        "recordDirectory": rec_dir.get("recordDirectory", ""),
        "recording": bool(rec.get("outputActive", False)),
        "paused": bool(rec.get("outputPaused", False)),
        "timecode": rec.get("outputTimecode", "00:00:00.000"),
        "durationMs": rec.get("outputDuration", 0),
        "bytes": rec.get("outputBytes", 0),
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        state = "錄影中" if result["recording"] else "待機"
        if result["recording"] and result["paused"]:
            state = "已暫停"
        print(f"OBS 版本: {result['obsVersion']} (WebSocket {result['obsWebSocketVersion']})")
        print(f"目前場景: {result['currentScene']}")
        print(f"錄影狀態: {state}")
        if result["recording"]:
            mb = result["bytes"] / (1024 * 1024)
            print(f"錄影時間: {result['timecode']} ({mb:.1f} MB)")
        print(f"錄影目錄: {result['recordDirectory']}")
    return result


def cmd_start(client: ObsWebSocketClient, args: argparse.Namespace) -> dict:
    if args.scene:
        client.call("SetCurrentProgramScene", {"sceneName": args.scene})

    target_dir = os.path.abspath(args.dir) if args.dir else None
    filename_fmt = None

    if args.output:
        parsed_dir, filename_fmt = _normalize_output_target(args.output)
        if parsed_dir and not target_dir:
            target_dir = parsed_dir

    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
        client.call("SetRecordDirectory", {"recordDirectory": target_dir})

    if filename_fmt:
        client.call(
            "SetProfileParameter",
            {
                "parameterCategory": "Output",
                "parameterName": "FilenameFormatting",
                "parameterValue": filename_fmt,
            },
        )

    client.call("StartRecord")
    rec_dir = client.call("GetRecordDirectory").get("recordDirectory", "")

    result = {
        "started": True,
        "scene": args.scene,
        "recordDirectory": rec_dir,
        "filenameFormatting": filename_fmt,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        msg = f"已開始錄影（目錄: {rec_dir}"
        if filename_fmt:
            msg += f"，檔名樣板: {filename_fmt}"
        if args.scene:
            msg += f"，場景: {args.scene}"
        msg += "）"
        print(msg)
    return result


def cmd_stop(client: ObsWebSocketClient, args: argparse.Namespace) -> dict:
    resp = client.call("StopRecord")
    output_path = resp.get("outputPath", "")
    result = {"stopped": True, "outputPath": output_path}

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"已停止錄影，檔案儲存於: {output_path}")
    return result


def cmd_scene(client: ObsWebSocketClient, args: argparse.Namespace) -> dict:
    if args.name and not args.list:
        client.call("SetCurrentProgramScene", {"sceneName": args.name})
        result = {"currentScene": args.name}
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"已切換場景至: {args.name}")
        return result

    resp = client.call("GetSceneList")
    current = (
        resp.get("currentProgramSceneName")
        or resp.get("sceneName")
        or ""
    )
    # OBS 回傳順序通常為由下而上，反轉成 UI 由上而下顯示較直覺
    scenes = [s.get("sceneName", "") for s in reversed(resp.get("scenes", []))]
    result = {"currentScene": current, "scenes": scenes}

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for name in scenes:
            marker = "*" if name == current else " "
            print(f" {marker} {name}")
    return result


def build_parser() -> argparse.ArgumentParser:
    epilog = """\
環境變數:
  OBS_WS_PASSWORD       OBS WebSocket 密碼（不應寫死於腳本或命令列參數中）
  OBS_WS_URL            WebSocket 位址（預設: ws://127.0.0.1:4455）

Mac 上 OBS 場景設定（螢幕擷取 + App 音訊擷取）:
  1. 場景新增「macOS 螢幕擷取」：擷取整個顯示器或指定會議視窗（Chrome / Zoom）。
  2. 場景新增「應用程式音訊擷取」：只擷取會議 App 聲音，免裝 BlackHole 虛擬音訊。
  3. 「工具 → WebSocket 伺服器設定」啟用 WebSocket (port 4455) 並設定密碼。

使用範例:
  export OBS_WS_PASSWORD="your-password"
  python3 scripts/obs_control.py status
  python3 scripts/obs_control.py scene
  python3 scripts/obs_control.py scene "ClassCapture"
  python3 scripts/obs_control.py start --output lecture_01
  python3 scripts/obs_control.py start -o ./runs/20261225/class_01.mp4 -s "ClassCapture"
  python3 scripts/obs_control.py stop
"""
    parser = argparse.ArgumentParser(
        prog="obs_control.py",
        description="透過 OBS WebSocket v5 協定控制 OBS 錄影與場景。",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("OBS_WS_URL", DEFAULT_WS_URL),
        help=f"OBS WebSocket 位址（預設讀取 OBS_WS_URL 或 {DEFAULT_WS_URL}）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="WebSocket 連線與請求逾時秒數（預設: 15.0）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式輸出結果（方便其他腳本解析）",
    )

    subparsers = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p_status = subparsers.add_parser("status", help="查詢 OBS 版本、目前場景與錄影狀態")
    p_status.set_defaults(func=cmd_status)

    p_start = subparsers.add_parser("start", help="開始錄影（可指定輸出檔名、目錄與場景）")
    p_start.add_argument(
        "-o", "--output",
        help="指定輸出檔名或路徑（例如 lecture_01 或 ./runs/run1/lecture_01.mp4）",
    )
    p_start.add_argument(
        "-d", "--dir",
        help="指定錄影輸出目錄（優先於 --output 中的目錄部分）",
    )
    p_start.add_argument(
        "-s", "--scene",
        help="開錄前先切換至指定場景名稱",
    )
    p_start.set_defaults(func=cmd_start)

    p_stop = subparsers.add_parser("stop", help="停止錄影並顯示輸出檔案路徑")
    p_stop.set_defaults(func=cmd_stop)

    p_scene = subparsers.add_parser("scene", help="列出所有場景或切換至指定場景")
    p_scene.add_argument(
        "name",
        nargs="?",
        help="目標場景名稱（省略時列出所有場景）",
    )
    p_scene.add_argument(
        "-l", "--list",
        action="store_true",
        help="列出所有場景",
    )
    p_scene.set_defaults(func=cmd_scene)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    password = os.environ.get("OBS_WS_PASSWORD", "")

    try:
        with ObsWebSocketClient(args.url, password=password, timeout=args.timeout) as client:
            args.func(client, args)
    except ObsError as exc:
        print(f"錯誤: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
