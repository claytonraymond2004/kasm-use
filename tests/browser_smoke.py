"""Run inside the built Docker image; no Kasm credentials or network required."""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=['--disable-dev-shm-usage'])
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto('data:text/html,<title>kasm-use smoke</title>')
        assert await page.title() == 'kasm-use smoke'
        await context.close()
        await browser.close()
    print('PASS: Chromium starts as the image user and closes cleanly.')

asyncio.run(main())
