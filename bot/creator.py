import asyncio, re, secrets, string
SERVERS={
 ("vless","germany"):"https://cybertunnel.org/v2ray-vless/germany/de1",
 ("vmess","germany"):"https://greenssh.com/v2ray-vmess/germany/de1",
 ("vless","france"):"https://sshmax.net/v2ray-vless/france/fr1",
 ("vmess","france"):"https://sshmax.net/v2ray-vmess/france/fr1",
 ("ssh","germany"):"https://greenssh.com/ssh-websocket/germany/de1",
 ("ssh","france"):"https://sshmax.net/ssh-websocket/france/fr1",
}
def gen_user():
    return "zed"+"".join(secrets.choice(string.ascii_lowercase+string.digits) for _ in range(8))
async def create_account(kind,country):
    print(f"CREATE start {kind} {country}",flush=True)
    url=SERVERS.get((kind,country))
    if not url: return None,"Country not available for this type yet."
    username=gen_user()
    try:
        from playwright.async_api import async_playwright
    except Exception as e:
        return None,f"Browser engine missing: {e}"
    try:
        async with async_playwright() as p:
            browser=await p.chromium.launch(headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
            page=await browser.new_page()
            await page.route("**/*",lambda r: r.abort() if r.request.resource_type in ("image","media","font") or any(x in r.request.url for x in ["googlesyndication","doubleclick","google-analytics","adservice"]) else r.continue_())
            await page.goto(url,timeout=60000,wait_until="commit")
            await page.mouse.move(200,200); await page.mouse.move(400,350,steps=20)
            await page.fill("input[name=username]",username)
            await page.keyboard.type("x"); await page.keyboard.press("Backspace")
            pw=page.locator("input[name=password]")
            if await pw.count(): await pw.fill("zed"+username[-6:])
            # wait aiCaptcha success token
            try:
                await page.wait_for_function("document.querySelector('input[name=\"ai-captcha-response\"]')?.value?.length>10",timeout=45000)
            except Exception:
                pass
            await page.click("input[name=submit], button[type=submit], input[type=submit]")
            await page.wait_for_load_state("domcontentloaded",timeout=60000)
            await asyncio.sleep(3)
            text=await page.inner_text("body")
            await browser.close()
    except Exception as e:
        print(f"CREATE error {e}",flush=True); return None,f"Creation failed: {e}"
    if username not in text and "success" not in text.lower() and "vless://" not in text and "vmess://" not in text:
        print("CREATE unconfirmed",text[:500],flush=True); return None,"Site did not confirm creation (captcha/server full). Try again later."
    # extract useful lines
    lines=[l.strip() for l in text.splitlines() if l.strip()]
    keep=[l for l in lines if any(k in l.lower() for k in ["username","host","port","uuid","vless://","vmess://","expire","password","sni","path","alter"])]
    return {"kind":kind,"country":country,"username":username,"details":"\n".join(keep[:25]) or text[:1500]},None
