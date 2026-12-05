"""Spice engine host: runs ngspice's shared library in its own process and answers JSON-RPC 2.0 on stdin/stdout."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # messages
import sys  # stdin and stdout
from pathlib import Path  # result files

from .spice import NgspiceShared, SimulationError  # the library wrapper


def handle(engine: NgspiceShared, msg: dict) -> dict:  # answer one request
    method = msg.get("method")  # what to do
    params = msg.get("params") or {}  # its arguments
    if method == "version":  # engine version
        return {"version": engine.version}  # e.g. "ngspice 42"
    if method == "run":  # simulate
        result = engine.run(params["netlist"])  # run the circuit
        out = params.get("out")  # result file (large data goes through files)
        if out:  # caller gave a file
            Path(out).parent.mkdir(parents=True, exist_ok=True)  # make the folder
            Path(out).write_text(json.dumps(result.to_dict()), encoding="utf-8")  # write it
            return {"out": out, "plots": [p.name for p in result.plots]}  # small answer
        return result.to_dict()  # inline answer
    if method == "ping":  # health check
        return {"ok": True}  # alive
    raise ValueError(f"Unknown method {method!r}")  # refuse


def main() -> int:  # read requests until stdin closes
    engine = None  # library loaded on first request
    for line in sys.stdin:  # one request per line
        if not line.strip():  # blank line
            continue  # ignore
        msg = json.loads(line)  # decode
        reply: dict = {"jsonrpc": "2.0", "id": msg.get("id")}  # reply skeleton
        try:  # engine errors become JSON-RPC errors
            if engine is None:  # first request
                engine = NgspiceShared()  # load ngspice
            reply["result"] = handle(engine, msg)  # answer
        except SimulationError as exc:  # circuit problem
            reply["error"] = {"code": 1, "message": str(exc), "data": {"log": exc.log}}  # error with the engine log
        except Exception as exc:  # anything else
            reply["error"] = {"code": 2, "message": f"{type(exc).__name__}: {exc}", "data": {"log": ""}}  # error text
        sys.stdout.write(json.dumps(reply) + "\n")  # send the answer
        sys.stdout.flush()  # push it out
    return 0  # stdin closed: exit


if __name__ == "__main__":  # run as "python -m axiom.engines.spice_host"
    sys.exit(main())  # serve requests
