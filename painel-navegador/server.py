import asyncio, hmac, os
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Response
from fastapi.responses import HTMLResponse
from playwright.async_api import async_playwright

TOKEN=os.environ["PANEL_TOKEN"]
if len(TOKEN)<32: raise RuntimeError("PANEL_TOKEN precisa ter pelo menos 32 caracteres")
DATA=Path(os.getenv("DATA_DIR","./data")); DATA.mkdir(parents=True,exist_ok=True)
START="https://affiliate.shopee.com.br/"
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
lock=asyncio.Lock(); session_lock=asyncio.Lock(); pw=context=page=None
@app.get("/health")
async def health():
 return Response(status_code=204)
@app.on_event("startup")
async def startup():
 global pw,context,page
 pw=await async_playwright().start()
 context=await pw.chromium.launch_persistent_context(str(DATA/"profile"),headless=True,viewport={"width":1280,"height":900})
 page=context.pages[0] if context.pages else await context.new_page()
 await page.goto(START,wait_until="domcontentloaded",timeout=60000)
@app.on_event("shutdown")
async def shutdown():
 if context: await context.close()
 if pw: await pw.stop()
@app.get("/",response_class=HTMLResponse)
async def home():
 return HTMLResponse((Path(__file__).parent/"static"/"index.html").read_text(),headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self' wss:"})
@app.websocket("/live")
async def live(ws:WebSocket):
 origin=ws.headers.get("origin","")
 host=ws.headers.get("host","")
 if urlparse(origin).scheme!="https" or urlparse(origin).netloc!=host:
  await ws.close(code=4403); return
 await ws.accept()
 try:
  msg=await asyncio.wait_for(ws.receive_json(),10)
  if not isinstance(msg,dict) or not hmac.compare_digest(str(msg.get("token","")),TOKEN):
   await ws.close(code=4401); return
  if session_lock.locked():
   await ws.close(code=4429); return
  await session_lock.acquire()
  async def frames():
   while True:
    async with lock: b=await page.screenshot(type="jpeg",quality=55)
    await ws.send_bytes(b)
    await asyncio.sleep(1.5)
  async def controls():
   while True:
    m=await ws.receive_json()
    async with lock:
     if m.get("type")=="click":
      x,y=m.get("x"),m.get("y")
      if type(x) is int and type(y) is int and 0<=x<1280 and 0<=y<900: await page.mouse.click(x,y)
     elif m.get("type")=="key":
      k=m.get("key","")
      if k in ("Enter","Tab","Backspace","Delete","Escape","ArrowUp","ArrowDown","ArrowLeft","ArrowRight","Home","End"): await page.keyboard.press(k)
     elif m.get("type")=="text":
      v=m.get("value","")
      if isinstance(v,str) and len(v)<=256: await page.keyboard.insert_text(v)
     elif m.get("type")=="scroll":
      d=m.get("delta",0)
      if type(d) is int and abs(d)<=1000: await page.mouse.wheel(0,d)
     elif m.get("type")=="home": await page.goto(START,wait_until="domcontentloaded",timeout=60000)
  a=asyncio.create_task(frames()); b=asyncio.create_task(controls())
  done,pending=await asyncio.wait([a,b],return_when=asyncio.FIRST_COMPLETED)
  for t in pending: t.cancel()
  for t in done: t.result()
 except (WebSocketDisconnect,asyncio.CancelledError): pass
 except Exception:
  try: await ws.close(code=1011)
  except Exception: pass
 finally:
  if session_lock.locked() and locals().get("a") is not None: session_lock.release()
