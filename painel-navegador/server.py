import os, asyncio, base64, hmac
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from playwright.async_api import async_playwright

TOKEN=os.getenv("PANEL_TOKEN","")
DATA=Path(os.getenv("DATA_DIR","./data")); DATA.mkdir(parents=True,exist_ok=True)
START=os.getenv("START_URL","https://affiliate.shopee.com.br/")
app=FastAPI(title="Painel de navegador Shopee")
security=HTTPBearer(auto_error=False)
pw=None; browser=None; context=None; page=None; lock=asyncio.Lock()
async def auth(c: HTTPAuthorizationCredentials=Depends(security)):
    if not TOKEN or not c or not hmac.compare_digest(c.credentials,TOKEN): raise HTTPException(401,"Token inválido")
    return True
async def ensure_browser():
    global pw,browser,context,page
    async with lock:
        if context is None:
            pw=await async_playwright().start()
            browser=await pw.chromium.launch_persistent_context(str(DATA/"profile"),headless=True,viewport={"width":1365,"height":900},device_scale_factor=1)
            page=browser.pages[0] if browser.pages else await browser.new_page()
            await page.goto(START,wait_until="domcontentloaded",timeout=60000)
    return page
@app.on_event("startup")
async def startup():
    if not TOKEN: print("ATENÇÃO: PANEL_TOKEN não configurado; configure antes de expor o servidor.")
@app.on_event("shutdown")
async def shutdown():
    if context: await context.close()
    if pw: await pw.stop()
@app.get("/",response_class=HTMLResponse)
async def home(): return (Path(__file__).parent/"static"/"index.html").read_text()
@app.get("/api/status")
async def status(ok:bool=Depends(auth)):
    p=await ensure_browser(); return {"url":p.url,"title":await p.title()}
@app.get("/api/screenshot")
async def screenshot(ok:bool=Depends(auth)):
    p=await ensure_browser(); b=await p.screenshot(type="jpeg",quality=65); return {"image":"data:image/jpeg;base64,"+base64.b64encode(b).decode()}
@app.post("/api/open")
async def open_page(body:dict,ok:bool=Depends(auth)):
    url=body.get("url","")
    if not url.startswith(("https://","http://")): raise HTTPException(400,"URL inválida")
    p=await ensure_browser(); await p.goto(url,wait_until="domcontentloaded",timeout=60000); return {"url":p.url,"title":await p.title()}
@app.post("/api/click")
async def click(body:dict,ok:bool=Depends(auth)):
    p=await ensure_browser(); text=body.get("text","").strip()
    if not text: raise HTTPException(400,"Texto do botão obrigatório")
    loc=p.get_by_text(text,exact=True)
    n=await loc.count()
    if n!=1: raise HTTPException(409,f"Alvo não único ({n}); nenhum clique executado")
    await loc.click(timeout=10000); return {"clicked":text}
@app.post("/api/fill")
async def fill(body:dict,ok:bool=Depends(auth)):
    p=await ensure_browser(); selector=body.get("selector",""); value=body.get("value","")
    if not selector: raise HTTPException(400,"Seletor obrigatório")
    loc=p.locator(selector)
    if await loc.count()!=1: raise HTTPException(409,"Campo não único; nada preenchido")
    await loc.fill(value); return {"filled":selector}
@app.get("/api/text")
async def text_page(ok:bool=Depends(auth)):
    p=await ensure_browser(); return {"text":(await p.locator("body").inner_text())[:18000]}
@app.websocket("/live")
async def live(ws:WebSocket):
    await ws.accept()
    try:
        token=ws.query_params.get("token","")
        if not TOKEN or not hmac.compare_digest(token,TOKEN): await ws.close(code=4401); return
        p=await ensure_browser()
        while True:
            b=await p.screenshot(type="jpeg",quality=55)
            await ws.send_bytes(b)
            await asyncio.sleep(1.0)
    except WebSocketDisconnect: pass
    except Exception: await ws.close()
