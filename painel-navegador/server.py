import asyncio, hmac, ipaddress, os, socket
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Response
from fastapi.responses import HTMLResponse
from playwright.async_api import async_playwright

TOKEN=os.environ["PANEL_TOKEN"]
if len(TOKEN)<32: raise RuntimeError("PANEL_TOKEN precisa ter pelo menos 32 caracteres")
DATA=Path(os.getenv("DATA_DIR","./data")); DATA.mkdir(parents=True,exist_ok=True)
START="https://shopee.com.br/"
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
lock=asyncio.Lock(); session_lock=asyncio.Lock(); pw=context=page=None

async def safe_url(raw):
    if not isinstance(raw,str) or len(raw)>2048: raise ValueError("Endereço inválido")
    u=urlparse(raw if "://" in raw else "https://"+raw)
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password:
        raise ValueError("Use um endereço público http ou https")
    host=u.hostname.lower().rstrip(".")
    if host in ("localhost","localhost.localdomain") or host.endswith((".localhost",".local",".internal")):
        raise ValueError("Endereço local não permitido")
    try:
        infos=await asyncio.get_running_loop().getaddrinfo(host,None,type=socket.SOCK_STREAM)
        ips={ipaddress.ip_address(x[4][0]) for x in infos}
        if not ips or any(not ip.is_global for ip in ips): raise ValueError("Endereço de rede privada não permitido")
    except ValueError: raise
    except Exception: raise ValueError("Não foi possível validar esse endereço")
    return u.geturl()

@app.get("/health")
async def health(): return Response(status_code=204)

@app.on_event("startup")
async def startup():
    global pw,context,page
    pw=await async_playwright().start()
    context=await pw.chromium.launch_persistent_context(str(DATA/"profile"),headless=True,viewport={"width":1280,"height":900})
    page=context.pages[0] if context.pages else await context.new_page()
    await page.goto(START,wait_until="domcontentloaded",timeout=60000)
    context.on("page", on_new_page)

async def on_new_page(new_page):
    global page
    page=new_page
    try: await page.bring_to_front()
    except Exception: pass

@app.on_event("shutdown")
async def shutdown():
    if context: await context.close()
    if pw: await pw.stop()

@app.get("/",response_class=HTMLResponse)
async def home():
    return HTMLResponse((Path(__file__).parent/"static"/"index.html").read_text(),headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self' wss:"})

@app.websocket("/live")
async def live(ws:WebSocket):
    origin=ws.headers.get("origin",""); host=ws.headers.get("host","")
    if urlparse(origin).scheme!="https" or urlparse(origin).netloc!=host:
        await ws.close(code=4403); return
    await ws.accept()
    acquired=False
    try:
        msg=await asyncio.wait_for(ws.receive_json(),10)
        if not isinstance(msg,dict) or not hmac.compare_digest(str(msg.get("token","")),TOKEN):
            await ws.close(code=4401); return
        if session_lock.locked():
            await ws.close(code=4429); return
        await session_lock.acquire(); acquired=True
        async def frames():
            while True:
                async with lock: shot=await page.screenshot(type="jpeg",quality=60)
                await ws.send_bytes(shot); await asyncio.sleep(0.4)
        async def controls():
            while True:
                m=await ws.receive_json()
                if not isinstance(m,dict): continue
                async with lock:
                    typ=m.get("type")
                    if typ=="click":
                        x,y=m.get("x"),m.get("y")
                        if type(x) is int and type(y) is int and 0<=x<1280 and 0<=y<900: await page.mouse.click(x,y)
                    elif typ=="key":
                        k=m.get("key","")
                        if k in ("Enter","Tab","Backspace","Delete","Escape","ArrowUp","ArrowDown","ArrowLeft","ArrowRight","Home","End"):
                            await page.keyboard.press(k)
                            await ws.send_json({"ack":"key","key":k,"ok":True})
                    elif typ=="text":
                        v=m.get("value","")
                        if isinstance(v,str) and len(v)<=512:
                            await page.keyboard.type(v,delay=4)
                            await ws.send_json({"ack":"text","length":len(v),"ok":True})
                    elif typ=="scroll":
                        d=m.get("delta",0)
                        if type(d) is int and abs(d)<=1500: await page.mouse.wheel(0,d)
                    elif typ=="navigate":
                        raw=m.get("url","")
                        try:
                            dest=await safe_url(raw)
                            await page.goto(dest,wait_until="commit",timeout=20000)
                            await ws.send_json({"ack":"navigate","url":page.url,"ok":True})
                        except Exception as e:
                            await ws.send_json({"ack":"navigate","ok":False,"error":str(e)[:240]})
                    elif typ=="back":
                        try:
                            await page.go_back(wait_until="commit",timeout=15000)
                            await ws.send_json({"ack":"navigate","url":page.url,"ok":True})
                        except Exception as e:
                            await ws.send_json({"ack":"navigate","ok":False,"error":str(e)[:240]})
                    elif typ=="forward":
                        try:
                            await page.go_forward(wait_until="commit",timeout=15000)
                            await ws.send_json({"ack":"navigate","url":page.url,"ok":True})
                        except Exception as e:
                            await ws.send_json({"ack":"navigate","ok":False,"error":str(e)[:240]})
                    elif typ=="home":
                        try:
                            await page.goto(START,wait_until="commit",timeout=20000)
                            await ws.send_json({"ack":"navigate","url":page.url,"ok":True})
                        except Exception as e:
                            await ws.send_json({"ack":"navigate","ok":False,"error":str(e)[:240]})
        tasks=[asyncio.create_task(frames()),asyncio.create_task(controls())]
        done,pending=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
        for t in pending: t.cancel()
        for t in done: t.result()
    except (WebSocketDisconnect,asyncio.CancelledError): pass
    except Exception:
        try: await ws.close(code=1011)
        except Exception: pass
    finally:
        if acquired: session_lock.release()
