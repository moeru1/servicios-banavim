from playwright.sync_api import sync_playwright

url = "https://banavim.mujeres.gob.mx/expedientes/EUV05038495674012025/caso-violencia/5110/agregar-seguimiento"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        print(f"Navigating to {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        print(f"Title: {page.title()}")
        html = page.content()
        print("HTML length:", len(html))
        print(html[:2000])
        browser.close()
except Exception as e:
    print("Error:", e)
