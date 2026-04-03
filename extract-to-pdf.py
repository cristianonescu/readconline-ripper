#!/usr/bin/env python3
"""
General-purpose script to extract lazy-loaded images from a webpage
and assemble them into a PDF. Useful for pages that serve images via
CDN with CORS restrictions (where browser-side extraction fails).

Requirements:
    pip install requests beautifulsoup4 Pillow selenium

Usage:
    python extract-to-pdf.py <url> [--output output.pdf] [--quality hq]
"""

import argparse
import io
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from PIL import Image

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC

    HAS_SELENIUM = True
except ImportError:
    HAS_SELENIUM = False


def extract_images_with_selenium(url: str, scroll_pause: float = 0.5) -> list[str]:
    """
    Use a headless browser to load the page, trigger lazy loading by
    scrolling, then collect all loaded image URLs from the target container.
    """
    if not HAS_SELENIUM:
        raise RuntimeError("selenium is required for this method. Install with: pip install selenium")

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    # Spoof a normal user-agent
    options.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )

    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(30)

    try:
        print(f"[*] Loading page: {url}")
        driver.get(url)
        time.sleep(3)  # Wait for initial JS to run

        # Scroll through the entire page to trigger lazy loading
        print("[*] Scrolling to trigger lazy image loading...")
        last_height = driver.execute_script("return document.body.scrollHeight")

        # Scroll in increments
        scroll_position = 0
        scroll_step = 800
        while scroll_position < last_height:
            scroll_position += scroll_step
            driver.execute_script(f"window.scrollTo(0, {scroll_position});")
            time.sleep(scroll_pause)
            last_height = driver.execute_script("return document.body.scrollHeight")

        # Also try scrolling each image into view individually
        # Adapt the selector to match your target page's structure
        images = driver.find_elements(By.CSS_SELECTOR, "#divImage img, .page-container img, .reader-content img, .comic-page img")

        if not images:
            # Fallback: grab all large images
            images = driver.find_elements(By.TAG_NAME, "img")

        print(f"[*] Found {len(images)} image elements, scrolling each into view...")
        for img in images:
            try:
                driver.execute_script("arguments[0].scrollIntoView();", img)
                time.sleep(0.3)
            except Exception:
                pass

        time.sleep(2)  # Final wait for last images to load

        # Collect non-placeholder image URLs
        image_urls = []
        for img in images:
            src = img.get_attribute("src") or ""
            natural_width = driver.execute_script("return arguments[0].naturalWidth;", img)
            # Filter out tiny placeholders and tracking pixels
            if src and natural_width and natural_width > 100 and "blank.gif" not in src:
                if src not in image_urls:
                    image_urls.append(src)

        print(f"[*] Collected {len(image_urls)} actual image URLs")
        return image_urls

    finally:
        driver.quit()


def extract_images_from_source(url: str, session: requests.Session) -> list[str]:
    """
    Fallback: parse the page HTML source for image URLs.
    Works when images are embedded directly in the HTML (not JS-injected).
    """
    print(f"[*] Fetching page source: {url}")
    resp = session.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # Try common comic reader containers
    containers = soup.select("#divImage, .page-container, .reader-content, .comic-page")
    if not containers:
        containers = [soup.body] if soup.body else [soup]

    image_urls = []
    for container in containers:
        for img in container.find_all("img"):
            src = img.get("src", "") or img.get("data-src", "") or img.get("data-original", "")
            if src and "blank.gif" not in src and "tracking" not in src:
                full_url = urljoin(url, src)
                if full_url not in image_urls:
                    image_urls.append(full_url)

    # Also look for image URLs in inline scripts (common pattern: lstImages.push("url"))
    for script in soup.find_all("script"):
        text = script.string or ""
        # Match common patterns for image URL arrays
        urls_in_script = re.findall(r'https?://[^\s"\'<>]+\.(?:jpg|jpeg|png|webp|gif)(?:[^\s"\'<>]*)', text)
        for u in urls_in_script:
            if u not in image_urls:
                image_urls.append(u)

    print(f"[*] Found {len(image_urls)} image URLs from source")
    return image_urls


def download_images(image_urls: list[str], referer: str) -> list[Image.Image]:
    """
    Download images via direct HTTP (no CORS restrictions outside browser).
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    })

    images = []
    for i, url in enumerate(image_urls):
        try:
            print(f"  [{i + 1}/{len(image_urls)}] Downloading...")
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content))
            # Convert to RGB if needed (PDF doesn't support RGBA/P modes well)
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            images.append(img)
        except Exception as e:
            print(f"  [!] Failed to download image {i + 1}: {e}")

    return images


def images_to_pdf(images: list[Image.Image], output_path: str):
    """
    Combine a list of PIL Images into a single PDF file.
    Each image becomes one page.
    """
    if not images:
        print("[!] No images to save.")
        return

    first, *rest = images
    first.save(
        output_path,
        "PDF",
        save_all=True,
        append_images=rest,
        resolution=150,
    )
    size_mb = Path(output_path).stat().st_size / (1024 * 1024)
    print(f"[+] Saved PDF: {output_path} ({len(images)} pages, {size_mb:.1f} MB)")


def main():
    parser = argparse.ArgumentParser(description="Extract page images to PDF")
    parser.add_argument("url", help="URL of the page to extract images from")
    parser.add_argument("--output", "-o", default=None, help="Output PDF filename")
    parser.add_argument(
        "--method",
        choices=["selenium", "source", "auto"],
        default="auto",
        help="Extraction method (default: auto — tries selenium first, falls back to source)",
    )
    parser.add_argument(
        "--scroll-pause",
        type=float,
        default=0.5,
        help="Seconds to pause between scrolls for lazy loading (default: 0.5)",
    )
    args = parser.parse_args()

    # Generate output filename from URL if not specified
    if not args.output:
        # Try to derive a meaningful name from the URL path
        path_parts = [p for p in args.url.split("/") if p and "?" not in p and "http" not in p]
        name = "_".join(path_parts[-2:]) if len(path_parts) >= 2 else "output"
        name = re.sub(r'[^\w\-.]', '_', name)
        args.output = f"{name}.pdf"

    image_urls = []

    # Step 1: Extract image URLs
    if args.method in ("auto", "selenium"):
        try:
            image_urls = extract_images_with_selenium(args.url, args.scroll_pause)
        except Exception as e:
            if args.method == "selenium":
                print(f"[!] Selenium extraction failed: {e}")
                sys.exit(1)
            print(f"[*] Selenium not available ({e}), falling back to source parsing...")

    if not image_urls and args.method in ("auto", "source"):
        session = requests.Session()
        session.headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        image_urls = extract_images_from_source(args.url, session)

    if not image_urls:
        print("[!] No images found. The page may require JavaScript rendering.")
        print("    Install selenium (pip install selenium) and try again.")
        sys.exit(1)

    # Step 2: Download images (CORS doesn't apply to server-side HTTP)
    print(f"\n[*] Downloading {len(image_urls)} images...")
    images = download_images(image_urls, referer=args.url)

    # Step 3: Assemble into PDF
    print(f"\n[*] Creating PDF...")
    images_to_pdf(images, args.output)


if __name__ == "__main__":
    main()
