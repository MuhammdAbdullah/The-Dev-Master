"""Download a PLC program from Axiom Studio to an OpenPLC v3 runtime (PC, Raspberry Pi or Linux box).

Uses the runtime's own web interface (port 8080), the same steps a person does in the browser:
log in, upload the .st file, confirm the program info, compile, wait for the compile log, start.
No vendor tools. Limits: OpenPLC's web login sends the password in plain HTTP, so use it only on a
trusted network; the runtime compiles the program itself with its own MatIEC, so a program that
Axiom's simulator accepts can still fail there (the runtime's log is shown word for word).
Downloading stops the running program on the runtime first, like any PLC download.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import http.cookiejar  # session cookie
import re  # parse pages
import time  # polling and timestamps
import urllib.parse  # form encoding
import urllib.request  # HTTP
import uuid  # multipart boundary
from dataclasses import dataclass, field  # records

OK_LINE = "Compilation finished successfully!"  # the runtime's success marker
ERR_LINE = "Compilation finished with errors!"  # the runtime's failure marker


class OpenPlcError(RuntimeError):  # any failed step, with a plain message
    """Raised when the runtime refuses a step or cannot be reached."""  # class purpose


@dataclass  # outcome of a download
class DownloadResult:  # what download() returns
    ok: bool  # compiled (and started when asked)
    file: str = ""  # program file name the runtime gave it
    log: str = ""  # the runtime's compile log, word for word
    status: str = ""  # Running or Stopped afterwards
    steps: list[str] = field(default_factory=list)  # what was done, in order


class OpenPlcClient:  # one logged-in browser-like session with a runtime
    """Talks to OpenPLC v3's web interface with a cookie session."""  # class purpose

    def __init__(self, url: str = "http://127.0.0.1:8080", user: str = "openplc", password: str = "openplc", timeout: float = 10.0) -> None:  # set up
        self.url = url.rstrip("/")  # base address
        self.user = user  # login name (OpenPLC's default is openplc)
        self.password = password  # password (default openplc; change it on a real runtime)
        self.timeout = timeout  # seconds per request
        self.jar = http.cookiejar.CookieJar()  # session cookie store
        handlers = [urllib.request.HTTPCookieProcessor(self.jar), urllib.request.ProxyHandler({})]  # cookies, and never send PLC traffic through a web proxy
        self.opener = urllib.request.build_opener(*handlers)  # HTTP client

    # ---- HTTP helpers -----------------------------------------------------
    def _req(self, path: str, data: bytes | None = None, headers: dict | None = None) -> tuple[str, str]:  # (final url, body text)
        req = urllib.request.Request(self.url + path, data=data, headers=headers or {})  # request
        try:  # network errors become plain messages
            with self.opener.open(req, timeout=self.timeout) as resp:  # send
                return resp.geturl(), resp.read().decode("utf-8", "replace")  # final URL and page
        except OSError as err:  # refused, timed out, DNS
            raise OpenPlcError(f"Cannot reach the OpenPLC runtime at {self.url}: {err}") from err  # report

    def _get(self, path: str) -> tuple[str, str]:  # GET
        return self._req(path)  # send

    def _post_form(self, path: str, fields: dict) -> tuple[str, str]:  # POST application/x-www-form-urlencoded
        body = urllib.parse.urlencode(fields).encode()  # encode
        return self._req(path, body, {"Content-Type": "application/x-www-form-urlencoded"})  # send

    def _post_file(self, path: str, field_name: str, filename: str, content: bytes) -> tuple[str, str]:  # POST multipart/form-data with one file
        boundary = "axiom" + uuid.uuid4().hex  # unique boundary
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\n"  # part header
                "Content-Type: application/octet-stream\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()  # file and end
        return self._req(path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})  # send

    # ---- steps ------------------------------------------------------------
    def login(self) -> None:  # open a session
        final, page = self._post_form("/login", {"username": self.user, "password": self.password})  # log in
        if "Bad credentials" in page or final.rstrip("/").endswith("/login"):  # refused
            raise OpenPlcError("The OpenPLC runtime refused the user name or password")  # report

    def status(self) -> str:  # "Running", "Stopped" or "Compiling"
        _, page = self._get("/dashboard")  # dashboard page
        m = re.search(r"Status:\s*<i>(\w+)</i>", page)  # left-bar status
        if m:  # found
            return m.group(1)  # state
        if "Compiling" in page:  # compile page shown instead
            return "Compiling"  # busy
        raise OpenPlcError("Could not read the runtime status (not logged in, or an unknown OpenPLC version)")  # report

    def upload(self, st_text: str, name: str, description: str = "") -> str:  # send the .st file and register it; returns the runtime's file name
        _, page = self._post_file("/upload-program", "file", "axiom_program.st", st_text.encode("utf-8"))  # upload
        m = re.search(r"value='([^']+\.st)' id='prog_file'", page)  # hidden file name field
        if not m:  # unexpected page
            raise OpenPlcError("The runtime did not accept the program file (is it compiling another program?)")  # report
        st_file = m.group(1)  # e.g. 123456.st
        self._post_form("/upload-program-action", {"prog_name": name, "prog_descr": description, "prog_file": st_file, "epoch_time": str(int(time.time()))})  # program info
        return st_file  # runtime's name

    def compile(self, st_file: str, wait_s: float = 300.0, poll_s: float = 1.0) -> tuple[bool, str]:  # compile on the runtime and wait for the log
        self._get("/compile-program?" + urllib.parse.urlencode({"file": st_file}))  # start compiling
        end = time.monotonic() + wait_s  # deadline
        log = ""  # last log text
        while time.monotonic() < end:  # poll
            _, log = self._get("/compilation-logs")  # log so far
            if OK_LINE in log:  # success
                return True, log  # done
            if ERR_LINE in log:  # failure
                return False, log  # done
            time.sleep(poll_s)  # wait
        raise OpenPlcError(f"The runtime was still compiling after {wait_s:.0f} s")  # report

    def start(self) -> None:  # run the PLC program
        self._get("/start_plc")  # start

    def stop(self) -> None:  # stop the PLC program
        self._get("/stop_plc")  # stop

    # ---- slave devices (OpenPLC polls Modbus I/O, e.g. Axiom's virtual remote I/O) ----
    def slave_devices(self) -> list[tuple[int, str]]:  # (id, name) of every configured slave device
        _, page = self._get("/modbus")  # list page
        ids = [int(x) for x in re.findall(r"modbus-edit-device\?table_id=(\d+)", page)]  # row ids
        names = re.findall(r"modbus-edit-device\?table_id=\d+'\">\s*<td>([^<]*)</td>", page)  # first cell = name
        return list(zip(ids, names + [""] * (len(ids) - len(names))))  # pairs

    def delete_slave_device(self, dev_id: int) -> None:  # remove one slave device
        self._get(f"/delete-device?dev_id={int(dev_id)}")  # delete

    def add_tcp_slave_device(self, name: str, ip: str, port: int, di: int, coils: int, ir: int, hr_write: int, unit: int = 1) -> None:  # add a Modbus TCP slave device
        self._post_form("/add-modbus-device", {"device_name": name, "device_protocol": "TCP", "device_id": str(unit), "device_ip": ip, "device_port": str(port),  # identity
                                               "device_cport": "", "device_baud": "115200", "device_parity": "None", "device_data": "8", "device_stop": "1", "device_pause": "0",  # serial fields (unused for TCP)
                                               "di_start": "0", "di_size": str(di), "do_start": "0", "do_size": str(coils), "ai_start": "0", "ai_size": str(ir),  # inputs
                                               "aor_start": "0", "aor_size": "0", "aow_start": "0", "aow_size": str(hr_write)})  # holding registers

    def download(self, st_text: str, name: str, description: str = "", start: bool = True, wait_s: float = 300.0) -> DownloadResult:  # all steps
        res = DownloadResult(False)  # result so far
        self.login()  # session
        res.steps.append(f"Logged in to {self.url} as {self.user}")  # record
        res.file = self.upload(st_text, name, description)  # upload
        res.steps.append(f"Uploaded the program as {res.file}")  # record
        ok, res.log = self.compile(res.file, wait_s)  # compile on the runtime
        res.steps.append("Compiled on the runtime" if ok else "The runtime's compiler reported errors (log below)")  # record
        if ok and start:  # start it
            self.start()  # run
            res.steps.append("Started the PLC")  # record
        res.status = self.status()  # final state
        res.ok = ok and (res.status == "Running" or not start)  # outcome
        return res  # finished


def openplc_program_text(project) -> str:  # the IEC text OpenPLC expects: one CONFIGURATION Config0 / RESOURCE Res0
    return project.iec_text()  # Axiom already writes Config0/Res0 with located globals (OpenPLC's address map)
