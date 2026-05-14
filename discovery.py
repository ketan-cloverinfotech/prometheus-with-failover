import os, asyncio, time
from threading import Lock
import httpx, yaml
from fastapi import FastAPI, HTTPException

CONFIG_PATH = os.environ.get("DISCOVERY_CONFIG", "/etc/discovery/config.yaml")

app = FastAPI()
lock = Lock()
cfg = {}
cfg_mtime = 0.0
state = {}


def load_config():
    global cfg, cfg_mtime
    with open(CONFIG_PATH) as f:
        new_cfg = yaml.safe_load(f)
    with lock:
        cfg = new_cfg
        cfg_mtime = os.path.getmtime(CONFIG_PATH)
        for prom in cfg["prometheus"]:
            state.setdefault(prom, {"healthy": True, "fail_streak": 0, "ok_streak": 0})
        for prom in list(state.keys()):
            if prom not in cfg["prometheus"]:
                del state[prom]
    print(f"[{time.strftime('%X')}] config loaded from {CONFIG_PATH}")


async def config_watcher():
    while True:
        try:
            mtime = os.path.getmtime(CONFIG_PATH)
            if mtime != cfg_mtime:
                load_config()
        except FileNotFoundError:
            print(f"[{time.strftime('%X')}] config file missing!")
        await asyncio.sleep(2)


async def health_loop():
    async with httpx.AsyncClient(timeout=3.0) as client:
        while True:
            with lock:
                proms = {k: v["health_url"] for k, v in cfg["prometheus"].items()}
                down_th = cfg["down_threshold"]
                up_th = cfg["up_threshold"]
                interval = cfg["poll_interval_sec"]
            for name, url in proms.items():
                ok = False
                try:
                    r = await client.get(url)
                    ok = (r.status_code == 200)
                except Exception:
                    ok = False
                with lock:
                    s = state[name]
                    if ok:
                        s["ok_streak"] += 1
                        s["fail_streak"] = 0
                        if not s["healthy"] and s["ok_streak"] >= up_th:
                            s["healthy"] = True
                            print(f"[{time.strftime('%X')}] {name} RECOVERED")
                    else:
                        s["fail_streak"] += 1
                        s["ok_streak"] = 0
                        if s["healthy"] and s["fail_streak"] >= down_th:
                            s["healthy"] = False
                            print(f"[{time.strftime('%X')}] {name} MARKED DOWN")
            await asyncio.sleep(interval)


@app.on_event("startup")
async def startup():
    load_config()
    asyncio.create_task(config_watcher())
    asyncio.create_task(health_loop())


@app.get("/sd/{prom_name}/targets")
def get_targets(prom_name: str):
    with lock:
        if prom_name not in cfg["prometheus"]:
            raise HTTPException(status_code=404, detail="unknown prometheus")
        my_targets = list(cfg["prometheus"][prom_name]["owns"])
        for peer, pcfg in cfg["prometheus"].items():
            if peer == prom_name:
                continue
            if not state[peer]["healthy"]:
                my_targets.extend(pcfg["owns"])
        addrs = [cfg["targets"][t] for t in my_targets if t in cfg["targets"]]
    return [{"targets": addrs, "labels": {"discovered_by": "python-sd", "owner": prom_name}}]


@app.get("/state")
def debug_state():
    with lock:
        return {"state": state, "config_mtime": cfg_mtime}
