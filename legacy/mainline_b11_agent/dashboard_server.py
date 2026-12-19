"""
LLM Agent Real-time Dashboard Server v2.1 (battleweb, T-20261210-001)

从 public.jsonl 同时解析：
  - daemon_{A,B}_llm_input / _tool_calls → LLM 面板
  - path=/v1/observe → 战场实况（units/credits/enemies/frame）
  - world_map API 响应 → map 尺寸 + 矿点（v2.1 新增：/v1/world 的 map 字段 → mapName）

SSE 推给前端，不需要 observer！

v2.1 新增（T-20261210-001，均为 additive，不改既有事件语义）：
  1. /api/stream 建连时先推一次当前状态快照（world_map 等），后连客户端也能拿到地图；
  2. GET /api/map_tmx?name=&token= —— runtime maps 目录白名单只读 .tmx（防路径穿越），
     口令校验：env BATTLEWEB_TOKEN 不存在或 token 不符 → 403；
  3. /battle → b11_agent/battleweb/ 静态托管（前端产物 + tilesets；
     tilesets/ 位图访问同样校验 token）。
"""
import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse, Response

app = FastAPI()

# ===== 全局状态 =====
state = {
    "daemons": {
        "A": {"llm_inputs": [], "tool_calls": [], "deposited": []},
        "B": {"llm_inputs": [], "tool_calls": [], "deposited": []},
    },
    "battlefield": None,   # 最新 /v1/observe 响应
    "world_map": None,     # map API 响应 {width, height, metalSpots}
    "map_name": None,      # /v1/world 响应的 map 字段（v2.1 新增，world_map.mapName 来源）
    "sequence": 0,
}

PUBLIC_JSONL = None
LAST_LINE_NO = 0
MAX_LLM_RECORDS = 20
MAX_DEPOSITED = 50

# v2.1：runtime maps 白名单根（b08 各 runtime 的 assets/ 目录；mapName 自带 maps/ 前缀）
RUNTIME_ROOT = Path(__file__).resolve().parent.parent / "runtime" / "b08"
# v2.1：battleweb 静态目录
BATTLEWEB_DIR = Path(__file__).resolve().parent / "battleweb"


async def tail_public_jsonl(path: str):
    """轮询 public.jsonl，解析所有行"""
    global LAST_LINE_NO
    print(f"[tail] watching {path}")
    while True:
        try:
            p = Path(path)
            if not p.exists():
                await asyncio.sleep(1); continue

            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > LAST_LINE_NO:
                new_lines = lines[LAST_LINE_NO:]
                LAST_LINE_NO = len(lines)
                changed = False

                for line in new_lines:
                    try:
                        d = json.loads(line.strip())
                    except Exception:
                        continue

                    note = d.get("note", "")
                    path_field = d.get("path", "")
                    method = d.get("method", "")

                    # --- Daemon LLM 事件 ---
                    for dm in ("A", "B"):
                        prefix = f"daemon_{dm}_"
                        if note.startswith(prefix):
                            tp = note[len(prefix):]
                            entry_time = d.get("_t", time.time())
                            if tp == "llm_input":
                                state["daemons"][dm]["llm_inputs"].append({
                                    "frame": d.get("frame"),
                                    "system_prompt": d.get("system_prompt", ""),
                                    "context_preview": d.get("context_preview", ""),
                                    "context_len": d.get("context_len", 0),
                                    "_t": entry_time,
                                })
                                state["daemons"][dm]["llm_inputs"] = state["daemons"][dm]["llm_inputs"][-MAX_LLM_RECORDS:]
                                changed = True
                            elif tp == "tool_calls":
                                tcs = d.get("tool_calls", [])
                                state["daemons"][dm]["tool_calls"].append({
                                    "frame": d.get("frame"),
                                    "count": d.get("count", len(tcs)),
                                    "names": [tc.get("name") for tc in tcs],
                                    "tool_calls": [
                                        {"name": tc.get("name"), "args": tc.get("args", {})}
                                        for tc in tcs
                                    ],
                                    "_t": entry_time,
                                })
                                state["daemons"][dm]["tool_calls"] = state["daemons"][dm]["tool_calls"][-MAX_LLM_RECORDS:]
                                changed = True
                            break  # daemon 事件只匹配一次

                    # --- /v1/observe → 战场实况 ---
                    if path_field == "/v1/observe":
                        resp = d.get("response", {})
                        if resp and "ownedUnits" in resp:
                            # 提取简化的战场快照
                            owned = resp.get("ownedUnits", [])
                            enemies = resp.get("visibleEnemies", [])
                            # 推断 map 尺寸：取所有单位/矿点的 max x,y
                            all_x = [u.get("x", 0) for u in owned] + [e.get("x", 0) for e in enemies]
                            all_y = [u.get("y", 0) for u in owned] + [e.get("y", 0) for e in enemies]
                            # 用已有 world_map 或推断
                            wm = state.get("world_map") or {}
                            bw = wm.get("width") or (max(all_x) + 200 if all_x else 1600)
                            bh = wm.get("height") or (max(all_y) + 200 if all_y else 1200)
                            # 取整
                            bw = int(bw / 100) * 100
                            bh = int(bh / 100) * 100

                            state["battlefield"] = {
                                "frame": resp.get("frame", 0),
                                "gameTimeMs": resp.get("gameTimeMs", 0),
                                "credits": resp.get("resources", {}).get("credits", 0),
                                "playerId": resp.get("playerId", "0"),
                                "worldEpoch": resp.get("worldEpoch", ""),
                                "width": bw,
                                "height": bh,
                                "ownedUnits": [
                                    {
                                        "id": u.get("id"),
                                        "type": u.get("type"),
                                        "x": u.get("x"),
                                        "y": u.get("y"),
                                        "hp": u.get("hp"),
                                        "maxHp": u.get("maxHp"),
                                        "team": u.get("playerId", 0),
                                    }
                                    for u in owned
                                ],
                                "enemies": [
                                    {
                                        "id": e.get("id"),
                                        "type": e.get("type"),
                                        "x": e.get("x"),
                                        "y": e.get("y"),
                                        "hp": e.get("hp"),
                                        "maxHp": e.get("maxHp"),
                                        "team": e.get("playerId", 1),
                                    }
                                    for e in enemies
                                ],
                                "metalSpots": wm.get("metalSpots", []),
                                "_t": time.time(),
                            }
                            changed = True

                    # --- world_map 响应（/v1/map；v2.1 另收 /v1/world 的 map 字段名） ---
                    if "map" in path_field.lower() or ("response" in d and "metalSpots" in d.get("response", {})):
                        resp = d.get("response", {})
                        if "metalSpots" in resp:
                            wm = {
                                "width": resp.get("width", 1600),
                                "height": resp.get("height", 1200),
                                "metalSpots": resp.get("metalSpots", []),
                            }
                            if state.get("map_name"):
                                wm["mapName"] = state["map_name"]
                            state["world_map"] = wm
                            changed = True
                    if path_field == "/v1/world" and isinstance((d.get("response") or {}).get("map"), str):
                        state["map_name"] = d["response"]["map"]
                        if state.get("world_map"):
                            state["world_map"] = {**state["world_map"], "mapName": state["map_name"]}
                            changed = True

                if changed:
                    state["sequence"] += 1

        except Exception as e:
            print(f"[tail] error: {e}")

        await asyncio.sleep(0.3)


# ===== SSE 推送 =====
async def sse_event_generator():
    last_seq = -1
    first = True
    while True:
        # v2.1：建连先推一次当前快照（后连客户端也能拿到 world_map 等），此后按 sequence 增量
        if first or state["sequence"] != last_seq:
            first = False
            last_seq = state["sequence"]
            payload = {
                "type": "update",
                "battlefield": state["battlefield"],
                "daemons": state["daemons"],
                "world_map": state["world_map"],
                "timestamp": time.time(),
            }
            yield f"event: update\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0.3)


# ===== v2.1：/api/map_tmx 白名单只读端点 + /battle 静态托管 =====
def _check_battleweb_token(token: str) -> bool:
    """env BATTLEWEB_TOKEN 不存在 → 直接 403（不降级）；存在则须精确匹配。"""
    expected = os.environ.get("BATTLEWEB_TOKEN")
    if not expected:
        return False
    return token == expected


def _resolve_map_tmx(name: str):
    """白名单解析 mapName（形如 maps/skirmish/xxx.tmx）到任一 runtime b08 assets/ 内的 .tmx。"""
    if not name or name.startswith("/") or name.startswith("\\") or ".." in name or ":" in name:
        return None
    if not name.lower().endswith(".tmx"):
        return None
    if RUNTIME_ROOT.is_dir():
        for runtime in RUNTIME_ROOT.iterdir():
            assets = runtime / "assets"
            if not assets.is_dir():
                continue
            target = (assets / name).resolve()
            try:
                target.relative_to(assets.resolve())
            except ValueError:
                continue
            if target.is_file():
                return target
    return None


@app.get("/api/map_tmx")
async def map_tmx(name: str = "", token: str = ""):
    if not _check_battleweb_token(token):
        return Response(status_code=403)
    target = _resolve_map_tmx(name)
    if target is None:
        return Response(status_code=403)
    return Response(content=target.read_bytes(), media_type="text/xml")


@app.get("/battle")
async def battle_index():
    index = BATTLEWEB_DIR / "index.html"
    if not index.is_file():
        return Response(status_code=404)
    return FileResponse(str(index))


@app.get("/battle/{path:path}")
async def battle_static(path: str, token: str = ""):
    # 前端代码无敏感信息：页面/JS 可不校验；tilesets/位图须校验 token
    if path.startswith("tilesets/") and not _check_battleweb_token(token):
        return Response(status_code=403)
    target = (BATTLEWEB_DIR / path).resolve()
    try:
        target.relative_to(BATTLEWEB_DIR.resolve())
    except ValueError:
        return Response(status_code=403)
    if not target.is_file():
        return Response(status_code=404)
    return FileResponse(str(target))


@app.get("/api/stream")
async def stream():
    return StreamingResponse(
        sse_event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/api/state")
async def snapshot():
    return JSONResponse({
        "battlefield": state["battlefield"],
        "daemons": state["daemons"],
        "world_map": state["world_map"],
    })


@app.get("/health")
async def health():
    return JSONResponse({
        "has_battlefield": state["battlefield"] is not None,
        "frame": state["battlefield"]["frame"] if state["battlefield"] else None,
        "credits": state["battlefield"]["credits"] if state["battlefield"] else None,
        "daemon_A_llm_count": len(state["daemons"]["A"]["llm_inputs"]),
        "daemon_B_llm_count": len(state["daemons"]["B"]["llm_inputs"]),
        "sequence": state["sequence"],
    })


@app.on_event("startup")
async def startup():
    global PUBLIC_JSONL
    PUBLIC_JSONL = app.state.public_jsonl
    asyncio.create_task(tail_public_jsonl(PUBLIC_JSONL))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--public-jsonl", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()

    app.state.public_jsonl = args.public_jsonl

    frontend_path = Path(__file__).parent / "dashboard.html"
    if frontend_path.exists():
        @app.get("/")
        async def root():
            return FileResponse(str(frontend_path))
        print(f"[frontend] serving {frontend_path}")

    import uvicorn
    print(f"[server] http://{args.host}:{args.port}")
    print(f"[server] public_jsonl={args.public_jsonl}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
