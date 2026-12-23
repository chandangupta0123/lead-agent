"""Optional Windows transport for machines with installed Chromium browsers."""
import json
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

from websocket import create_connection


class BrowserPage:
    def __init__(self, socket):
        self.socket = socket
        self.sequence = 0
        self.url = ""

    def call(self, method: str, **params) -> dict:
        self.sequence += 1
        self.socket.send(json.dumps(dict(id=self.sequence, method=method, params=params)))
        while True:
            reply = json.loads(self.socket.recv())
            if reply.get("id") == self.sequence:
                if "error" in reply:
                    raise RuntimeError(reply["error"]["message"])
                return reply["result"]

    def evaluate(self, function: str):
        result = self.call("Runtime.evaluate", expression=f"({function})()", returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError("DOM evaluation failed")
        return result["result"].get("value")

    def goto(self, url: str, **kwargs):
        from types import SimpleNamespace

        response = self.call("Page.navigate", url=url)
        if response.get("errorText"):
            raise RuntimeError(response["errorText"])
        time.sleep(3)
        self.url = self.evaluate("()=>location.href")
        code = self.evaluate("()=>performance.getEntriesByType('navigation')[0].responseStatus")
        return SimpleNamespace(ok=200 <= code < 400, status=code, headers={})

    def title(self) -> str:
        return self.evaluate("()=>document.title")

    def wait_for_timeout(self, milliseconds: int) -> None:
        time.sleep(milliseconds / 1000)

    def wait_for_function(self, expression: str, timeout: int) -> None:
        end = time.monotonic() + timeout / 1000
        while time.monotonic() < end:
            if self.evaluate("()=>" + expression):
                return
            time.sleep(.25)
        raise TimeoutError("No rendered body text")


def browser_binary(channel: str) -> Path:
    locations = {"chrome": "Google/Chrome/Application/chrome.exe",
                 "brave": "BraveSoftware/Brave-Browser/Application/brave.exe",
                 "edge-cdp": "Microsoft/Edge/Application/msedge.exe"}
    for name in (["chrome", "brave"] if channel == "chrome" else [channel]):
        for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.getenv(root):
                path = Path(os.environ[root]) / locations[name]
                if path.is_file():
                    return path
    raise FileNotFoundError(f"Browser unavailable for {channel}")


@contextmanager
def browser_page(channel: str):
    binary = browser_binary(channel)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        process = subprocess.Popen([str(binary), "--headless=new", "--no-first-run",
                                    "--remote-debugging-port=0", "--user-data-dir=" + profile,
                                    "about:blank"], stderr=subprocess.DEVNULL)
        socket = None
        try:
            port_file = Path(profile) / "DevToolsActivePort"
            for _ in range(100):
                if port_file.exists():
                    break
                time.sleep(.2)
            port = int(port_file.read_text().splitlines()[0])
            with urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as response:
                tabs = json.load(response)
            endpoint = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
            socket = create_connection(endpoint, suppress_origin=True, timeout=25)
            yield BrowserPage(socket)
        finally:
            if socket:
                socket.close()
            process.terminate()
            process.wait(timeout=10)
