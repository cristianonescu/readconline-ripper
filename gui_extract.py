#!/usr/bin/env python3
"""
GUI tool for extracting images from web pages and exporting to
multiple formats: PDF (single or per-page), JPG folder, DOCX, HTML, CBZ.

Requirements:
    pip install requests beautifulsoup4 Pillow selenium python-docx

Usage:
    python3 gui_extract.py
"""

import io
import re
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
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
    HAS_SELENIUM = True
except ImportError:
    HAS_SELENIUM = False

try:
    from webdriver_manager.chrome import ChromeDriverManager
    HAS_WDM = True
except ImportError:
    HAS_WDM = False

try:
    from docx import Document
    from docx.shared import Inches
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


EXPORT_FORMATS = [
    "PDF (single file)",
    "PDF (one per page)",
    "JPG folder",
    "PNG folder",
    "DOCX",
    "HTML",
    "CBZ (comic archive)",
]

FORMAT_KEYS = {
    "PDF (single file)":   "pdf_single",
    "PDF (one per page)":  "pdf_multi",
    "JPG folder":          "jpg",
    "PNG folder":          "png",
    "DOCX":                "docx",
    "HTML":                "html",
    "CBZ (comic archive)": "cbz",
}

FORMAT_HINTS = {
    "PDF (single file)":   "All pages combined into one PDF",
    "PDF (one per page)":  "Each page saved as a separate PDF in a folder",
    "JPG folder":          "Each page as a high-quality JPEG file",
    "PNG folder":          "Each page as a lossless PNG file",
    "DOCX":                "Word document with one image per page",
    "HTML":                "Offline HTML viewer with image folder",
    "CBZ (comic archive)": "Comic Book ZIP — standard for comic readers",
}


# ── Extraction logic ──────────────────────────────────────────────────────────


def _make_chrome_driver():
    """Create a headless Chrome driver with auto-managed ChromeDriver version and ad blocking."""
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-popup-blocking")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-dev-shm-usage")
    # Block ads and popups at the preference level
    options.add_experimental_option("prefs", {
        "profile.default_content_setting_values.popups": 2,
        "profile.default_content_setting_values.notifications": 2,
        "profile.managed_default_content_settings.images": 1,
    })
    options.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
    )
    if HAS_WDM:
        service = Service(ChromeDriverManager().install())
        return webdriver.Chrome(service=service, options=options)
    else:
        return webdriver.Chrome(options=options)


def _dismiss_ads(driver):
    """Close ad overlays, popups, and click-through blockers."""
    # Close any overlay/modal by clicking common close buttons
    close_selectors = [
        ".close-btn", ".ad-close", "#close", ".modal-close",
        "[class*='close']", "[id*='close']", ".dismiss",
        "a[href='#'][onclick]",  # common "close" links
    ]
    for sel in close_selectors:
        try:
            btns = driver.find_elements(By.CSS_SELECTOR, sel)
            for btn in btns:
                if btn.is_displayed():
                    btn.click()
                    time.sleep(0.3)
        except Exception:
            pass

    # Click "Hide" links that dismiss ad panels
    try:
        for link in driver.find_elements(By.LINK_TEXT, "Hide"):
            if link.is_displayed():
                link.click()
                time.sleep(0.3)
    except Exception:
        pass

    # Remove ad overlays and iframes via JS
    driver.execute_script("""
        // Remove ad iframes
        document.querySelectorAll('iframe').forEach(f => f.remove());
        // Remove fixed/absolute positioned overlays likely to be ads
        document.querySelectorAll('div[style*="position: fixed"], div[style*="position:fixed"]').forEach(el => {
            if (el.id !== 'divImage' && !el.querySelector('img[src*="rconet"]'))
                el.remove();
        });
        // Remove common ad containers
        document.querySelectorAll('[class*="ad-"], [class*="ads-"], [id*="ad-"], [id*="ads-"], .adsbygoogle').forEach(el => el.remove());
        // Remove overlay divs covering the page
        document.querySelectorAll('div[style*="z-index"]').forEach(el => {
            var z = parseInt(window.getComputedStyle(el).zIndex);
            if (z > 1000 && !el.querySelector('img')) el.remove();
        });
    """)


def _try_switch_server(driver, preferred="Server 1", log_fn=print):
    """Click the preferred server button if available (Server 1 = rconet, Server 2 = blogspot).
    Waits for the page to fully reload after switching."""
    try:
        # Check if the preferred server is already active (bold/selected)
        links = driver.find_elements(By.LINK_TEXT, preferred)
        if not links:
            links = driver.find_elements(By.PARTIAL_LINK_TEXT, preferred)
        for link in links:
            if link.is_displayed():
                # Check if it's already the active server (some sites bold the active one)
                parent = link.find_element(By.XPATH, "..")
                if "selected" in (parent.get_attribute("class") or ""):
                    log_fn("{} already active".format(preferred))
                    return True

                log_fn("Switching to {}...".format(preferred))
                link.click()

                # Wait for page to reload after server switch
                time.sleep(3)
                # Wait until LoadNextPages (or similar) is defined again
                for _ in range(10):
                    ready = driver.execute_script(
                        "return typeof LoadNextPages === 'function' "
                        "|| document.querySelectorAll('#divImage img').length > 0;")
                    if ready:
                        break
                    time.sleep(1)
                time.sleep(2)
                return True
    except Exception as e:
        log_fn("Server switch failed: {}".format(e))
    return False


def _force_load_all_images(driver, log_fn=print):
    """Try to force-load all lazy images by calling the page's own loader function."""
    result = driver.execute_script("""
        // Method 1: Call LoadNextPages directly (readcomiconline-style sites)
        if (typeof LoadNextPages === 'function') {
            var total = document.querySelectorAll('#divImage img').length;
            LoadNextPages(total + 10);
            return 'LoadNextPages';
        }
        // Method 2: Trigger any lazy-load by replacing blank src with data-src
        var changed = 0;
        document.querySelectorAll('img[data-src], img[data-original], img[data-lazy]').forEach(function(img) {
            var src = img.getAttribute('data-src') || img.getAttribute('data-original') || img.getAttribute('data-lazy');
            if (src && img.src.includes('blank')) {
                img.src = src;
                changed++;
            }
        });
        if (changed > 0) return 'data-attr:' + changed;
        return 'none';
    """)
    if result and result != 'none':
        log_fn("Force-loaded images via: {}".format(result))
    return result


def _extract_page_by_page(driver, container_sel, img_sel, min_width, log_fn=print):
    """Extract images one page at a time using the page selector dropdown.
    More reliable than all-pages mode — no lazy-loading issues."""

    # Check if page selector exists
    has_select = driver.execute_script(
        "return document.getElementById('selectPage') !== null;")
    if not has_select:
        return None  # Not a page-by-page site, caller should use all-pages mode

    total_pages = driver.execute_script(
        "return document.getElementById('selectPage').options.length;")
    log_fn("Page-by-page mode: {} pages detected".format(total_pages))

    image_urls = []
    for page_num in range(1, total_pages + 1):
        # Navigate to page via the select dropdown
        # Use native JS event dispatch as jQuery may not always be available
        driver.execute_script("""
            var sel = document.getElementById('selectPage');
            sel.value = '{}';
            if (typeof jQuery !== 'undefined' && typeof $ === 'function') {{
                try {{ $(sel).trigger('change'); }} catch(e) {{}}
            }}
            sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
        """.format(page_num))
        time.sleep(1.5)

        # Wait for the big image to load
        for _ in range(10):
            loaded = driver.execute_script("""
                var imgs = document.querySelectorAll('{}');
                for (var i = 0; i < imgs.length; i++) {{
                    if (imgs[i].naturalWidth > 500 && !imgs[i].src.includes('blank.gif'))
                        return imgs[i].src;
                }}
                return '';
            """.format(
                ("{} {}".format(container_sel, img_sel)).strip() if container_sel else "img"
            ))
            if loaded:
                break
            time.sleep(0.5)

        if loaded and loaded not in image_urls:
            image_urls.append(loaded)
            if page_num % 5 == 0 or page_num == total_pages:
                log_fn("  Page {}/{} collected".format(page_num, total_pages))
        else:
            log_fn("  [!] Page {}: no image found, retrying...".format(page_num))
            # Retry: re-trigger the page change and wait longer
            driver.execute_script("""
                var sel = document.getElementById('selectPage');
                sel.value = '{}';
                if (typeof jQuery !== 'undefined' && typeof $ === 'function') {{
                    try {{ $(sel).trigger('change'); }} catch(e) {{}}
                }}
                sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
            """.format(page_num))
            time.sleep(3)
            for _ in range(8):
                loaded = driver.execute_script("""
                    var imgs = document.querySelectorAll('#divImage img, img');
                    for (var i = 0; i < imgs.length; i++) {
                        if (imgs[i].naturalWidth > 500 && !imgs[i].src.includes('blank.gif'))
                            return imgs[i].src;
                    }
                    return '';
                """)
                if loaded and loaded not in image_urls:
                    break
                time.sleep(1)
            if loaded and loaded not in image_urls:
                image_urls.append(loaded)
                log_fn("  Page {}/{} collected (retry)".format(page_num, total_pages))
            else:
                log_fn("  [!] Page {}: skipped".format(page_num))

    log_fn("Collected {} image URLs (page-by-page)".format(len(image_urls)))
    return image_urls


def _extract_all_pages(driver, container_sel, img_sel, min_width, scroll_pause, log_fn=print):
    """Extract images from all-pages mode using force-load. Fallback method."""

    _dismiss_ads(driver)
    time.sleep(1)
    _try_switch_server(driver, "Server 1", log_fn)
    _dismiss_ads(driver)
    time.sleep(1)

    _force_load_all_images(driver, log_fn)
    time.sleep(2)

    for wait_round in range(15):
        loaded = driver.execute_script("""
            var imgs = document.querySelectorAll('#divImage img, img');
            var count = 0;
            imgs.forEach(function(img) {
                if (img.naturalWidth > 100 && !img.src.includes('blank.gif')) count++;
            });
            return count;
        """)
        if loaded >= 10:
            break
        if wait_round > 0 and wait_round % 3 == 0:
            _force_load_all_images(driver, log_fn)
        time.sleep(1)

    page_height = driver.execute_script("return document.body.scrollHeight")
    pos = 0
    while pos < page_height:
        pos += 800
        driver.execute_script("window.scrollTo(0, {});".format(pos))
        time.sleep(scroll_pause)
    time.sleep(1)
    _force_load_all_images(driver, log_fn)
    time.sleep(2)

    full_selector = ("{} {}".format(container_sel, img_sel)).strip() if container_sel else img_sel
    images = driver.find_elements(By.CSS_SELECTOR, full_selector)
    if not images:
        images = driver.find_elements(By.TAG_NAME, "img")

    urls = []
    for img in images:
        src = img.get_attribute("src") or ""
        nw = driver.execute_script("return arguments[0].naturalWidth;", img)
        if src and nw and nw >= min_width and "blank.gif" not in src:
            if src not in urls:
                urls.append(src)

    log_fn("Collected {} image URLs (all-pages)".format(len(urls)))
    return urls


def extract_images_selenium(url, container_sel, img_sel, min_width, scroll_pause, log_fn=print):
    driver = _make_chrome_driver()
    try:
        # Force page-by-page mode (readType=0) for reliability
        import re as _re
        page_url = _re.sub(r'readType=\d+', 'readType=0', url)
        if 'readType=' not in page_url:
            sep = '&' if '?' in page_url else '?'
            page_url += sep + 'readType=0'

        log_fn("Loading page: " + page_url)
        driver.set_page_load_timeout(60)
        driver.get(page_url)
        time.sleep(5)

        _dismiss_ads(driver)
        time.sleep(1)
        _try_switch_server(driver, "Server 1", log_fn)
        _dismiss_ads(driver)
        time.sleep(1)

        # Try page-by-page extraction first (most reliable)
        image_urls = _extract_page_by_page(
            driver, container_sel, img_sel, min_width, log_fn)

        # If page-by-page didn't work (no page selector), fall back to all-pages
        if image_urls is None:
            log_fn("No page selector found, switching to all-pages mode...")
            all_url = _re.sub(r'readType=\d+', 'readType=1', url)
            if 'readType=' not in all_url:
                sep = '&' if '?' in all_url else '?'
                all_url += sep + 'readType=1'
            driver.get(all_url)
            time.sleep(5)
            image_urls = _extract_all_pages(
                driver, container_sel, img_sel, min_width, scroll_pause, log_fn)

            if len(image_urls) < 5:
                log_fn("Only {} images, retrying...".format(len(image_urls)))
                driver.refresh()
                time.sleep(6)
                image_urls = _extract_all_pages(
                    driver, container_sel, img_sel, min_width, scroll_pause, log_fn)

        # Grab cookies for download auth
        cookies = {c["name"]: c["value"] for c in driver.get_cookies()}
        extract_images_selenium._last_cookies = cookies
        extract_images_selenium._last_user_agent = driver.execute_script(
            "return navigator.userAgent;")

        return image_urls
    finally:
        driver.quit()

# Initialize cookie storage
extract_images_selenium._last_cookies = {}
extract_images_selenium._last_user_agent = ""


def detect_page_selectors(url, log_fn=print):
    """Load a page and auto-detect the container, image selector, and available images.
    Returns dict with detected selectors and image count."""
    driver = _make_chrome_driver()
    try:
        log_fn("Auto-detecting page structure...")
        driver.set_page_load_timeout(60)
        driver.get(url)
        time.sleep(4)

        # Scroll fully to load lazy images
        page_height = driver.execute_script("return document.body.scrollHeight")
        pos = 0
        while pos < page_height:
            pos += 800
            driver.execute_script("window.scrollTo(0, {});".format(pos))
            time.sleep(0.3)
        time.sleep(2)

        # Try common container selectors
        candidates = [
            "#divImage", ".chapter-container", ".reader-content",
            ".page-container", "#centerDivVideo", ".comic-page",
            "#comic-page", "#content-images", ".reading-content",
            "#images", ".chapter-content",
        ]
        detected_container = ""
        detected_count = 0
        for sel in candidates:
            try:
                elems = driver.find_elements(By.CSS_SELECTOR, sel + " img")
                big = [e for e in elems if driver.execute_script(
                    "return arguments[0].naturalWidth;", e) > 100]
                if len(big) > detected_count:
                    detected_count = len(big)
                    detected_container = sel
            except Exception:
                pass

        # If no container found, count all big images
        if detected_count == 0:
            all_imgs = driver.find_elements(By.TAG_NAME, "img")
            big = [e for e in all_imgs if driver.execute_script(
                "return arguments[0].naturalWidth;", e) > 100]
            detected_count = len(big)

        # Detect available options (quality, reading mode) from dropdowns/selects
        selects = driver.find_elements(By.TAG_NAME, "select")
        select_info = []
        for s in selects:
            try:
                name = s.get_attribute("id") or s.get_attribute("name") or ""
                opts = s.find_elements(By.TAG_NAME, "option")
                opt_texts = [o.text for o in opts[:20]]
                if opt_texts:
                    select_info.append({"name": name, "options": opt_texts})
            except Exception:
                pass

        # Get page title
        title = driver.title

        result = {
            "container": detected_container,
            "img_sel": "img",
            "image_count": detected_count,
            "title": title,
            "selects": select_info,
        }
        log_fn("Detected: container='{}', {} images".format(
            detected_container, detected_count))
        return result
    finally:
        driver.quit()


def extract_images_source(url, container_sel, img_sel, session, log_fn=print):
    log_fn("Fetching page source: " + url)
    resp = session.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    containers = soup.select(container_sel) if container_sel else [soup.body or soup]
    sel = img_sel or "img"
    image_urls = []
    for container in containers:
        for img in container.select(sel):
            src = img.get("src", "") or img.get("data-src", "") or img.get("data-original", "")
            if src and "blank.gif" not in src:
                full_url = urljoin(url, src)
                if full_url not in image_urls:
                    image_urls.append(full_url)
    for script in soup.find_all("script"):
        text = script.string or ""
        found = re.findall(r'https?://[^\s"\'<>]+\.(?:jpg|jpeg|png|webp)(?:[^\s"\'<>]*)', text)
        for u in found:
            if u not in image_urls:
                image_urls.append(u)
    log_fn("Found {} image URLs from source".format(len(image_urls)))
    return image_urls


def _extract_issue_number(title):
    """Extract the issue/chapter number from a title.
    Prefers '#N' pattern, falls back to the last number in the string.
    This avoids grabbing year numbers like '2022' from 'Fairyland (2022) Issue #49'.
    """
    # Try '#N' pattern first (e.g. "Issue #49")
    m = re.search(r'#(\d+)', title)
    if m:
        return int(m.group(1))
    # Try 'Issue N' or 'Chapter N' pattern
    m = re.search(r'(?:issue|chapter|episode|vol|part)\s*(\d+)', title, re.IGNORECASE)
    if m:
        return int(m.group(1))
    # Fall back to last number in the string
    all_nums = re.findall(r'(\d+)', title)
    if all_nums:
        return int(all_nums[-1])
    return None


def discover_issues(series_url, link_sel, session, log_fn=print):
    log_fn("Discovering issues from: " + series_url)
    resp = session.get(series_url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    links = []
    if link_sel:
        links = soup.select(link_sel)
    else:
        for sel in ["table.listing a", ".chapter-list a", ".list-chapter a",
                    "#chapterlist a", ".chapters a", ".issue-list a"]:
            links = soup.select(sel)
            if links:
                break
    if not links:
        all_links = soup.find_all("a", href=True)
        pattern = re.compile(r'(issue|chapter|episode)[\s\-_/]?\d', re.IGNORECASE)
        links = [a for a in all_links if pattern.search(a.get("href", "") + a.get_text())]
    seen = set()
    issues = []
    for link in links:
        href = link.get("href", "")
        full_url = urljoin(series_url, href)
        title = link.get_text(strip=True) or href.split("/")[-1]
        if full_url not in seen:
            seen.add(full_url)
            issues.append({"title": title, "url": full_url})
    if len(issues) >= 2:
        n0 = _extract_issue_number(issues[0]["title"])
        n1 = _extract_issue_number(issues[-1]["title"])
        if n0 is not None and n1 is not None and n0 > n1:
            issues.reverse()
    log_fn("Found {} issues".format(len(issues)))
    return issues


def download_images(image_urls, referer, log_fn=print):
    session = requests.Session()

    # Use the browser's user-agent and cookies if available (avoids 403)
    ua = extract_images_selenium._last_user_agent or (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
    )
    session.headers.update({
        "User-Agent": ua,
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Fetch-Dest": "image",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": "cross-site",
    })
    # Apply browser cookies
    for name, value in extract_images_selenium._last_cookies.items():
        session.cookies.set(name, value)

    images = []
    for i, url in enumerate(image_urls):
        # Try up to 2 times with different referers
        last_err = None
        for attempt in range(2):
            try:
                log_fn("  Downloading image {}/{}...".format(i + 1, len(image_urls)))
                if attempt == 1:
                    # Retry with the image's own domain as referer
                    from urllib.parse import urlparse
                    parsed = urlparse(url)
                    session.headers["Referer"] = "{}://{}".format(parsed.scheme, parsed.netloc)
                resp = session.get(url, timeout=30)
                resp.raise_for_status()
                img = Image.open(io.BytesIO(resp.content))
                if img.mode in ("RGBA", "P", "LA"):
                    img = img.convert("RGB")
                images.append(img)
                last_err = None
                break
            except Exception as e:
                last_err = e
                if attempt == 0 and "403" in str(e):
                    log_fn("  [!] 403 on attempt 1, retrying with alt referer...")
                    continue
                break
        if last_err:
            log_fn("  [!] Failed image {}: {}".format(i + 1, last_err))

    return images


# ── Export functions ──────────────────────────────────────────────────────────


def export_pdf_single(images, output_path, log_fn=print):
    if not images:
        log_fn("No images to save!")
        return
    first = images[0]
    rest = images[1:]
    first.save(output_path, "PDF", save_all=True, append_images=rest, resolution=150)
    size_mb = Path(output_path).stat().st_size / (1024 * 1024)
    log_fn("Saved: {} ({} pages, {:.1f} MB)".format(output_path, len(images), size_mb))


def export_pdf_multi(images, output_dir, base_name, log_fn=print):
    folder = Path(output_dir) / base_name
    folder.mkdir(parents=True, exist_ok=True)
    for i, img in enumerate(images):
        path = folder / "page_{:03d}.pdf".format(i + 1)
        img.save(str(path), "PDF", resolution=150)
    log_fn("Saved {} PDFs in: {}".format(len(images), folder))


def export_images(images, output_dir, base_name, fmt="jpg", log_fn=print):
    folder = Path(output_dir) / base_name
    folder.mkdir(parents=True, exist_ok=True)
    ext = "jpg" if fmt == "jpg" else "png"
    for i, img in enumerate(images):
        path = folder / "page_{:03d}.{}".format(i + 1, ext)
        if fmt == "jpg":
            img.save(str(path), "JPEG", quality=95)
        else:
            img.save(str(path), "PNG")
    total_mb = sum(f.stat().st_size for f in folder.iterdir()) / (1024 * 1024)
    log_fn("Saved {} {} files in: {} ({:.1f} MB)".format(len(images), ext.upper(), folder, total_mb))


def export_docx(images, output_path, log_fn=print):
    if not HAS_DOCX:
        log_fn("[!] python-docx not installed. Run: pip install python-docx")
        return
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.3)
        section.bottom_margin = Inches(0.3)
        section.left_margin = Inches(0.3)
        section.right_margin = Inches(0.3)
    usable_width = Inches(7.4)
    for i, img in enumerate(images):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        para = doc.add_paragraph()
        para.alignment = 1
        run = para.add_run()
        run.add_picture(buf, width=usable_width)
        if i < len(images) - 1:
            doc.add_page_break()
    doc.save(output_path)
    size_mb = Path(output_path).stat().st_size / (1024 * 1024)
    log_fn("Saved: {} ({} pages, {:.1f} MB)".format(output_path, len(images), size_mb))


def export_html(images, output_dir, base_name, log_fn=print):
    folder = Path(output_dir) / base_name
    folder.mkdir(parents=True, exist_ok=True)
    img_folder = folder / "images"
    img_folder.mkdir(exist_ok=True)
    img_tags = []
    for i, img in enumerate(images):
        img_path = img_folder / "page_{:03d}.jpg".format(i + 1)
        img.save(str(img_path), "JPEG", quality=92)
        img_tags.append(
            '    <div class="page">\n'
            '      <img src="images/page_{:03d}.jpg" alt="Page {}" loading="lazy" />\n'
            '      <span class="page-num">Page {}</span>\n'
            '    </div>'.format(i + 1, i + 1, i + 1)
        )
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    body {{
      background: #1a1a1a; color: #ccc;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex; flex-direction: column; align-items: center; padding: 20px 0;
    }}
    h1 {{ margin: 20px 0; font-size: 1.4em; color: #eee; }}
    .page {{ margin: 4px 0; position: relative; max-width: 1000px; width: 100%; }}
    .page img {{ width: 100%; height: auto; display: block; }}
    .page-num {{
      position: absolute; bottom: 8px; right: 12px;
      background: rgba(0,0,0,0.6); color: #fff;
      padding: 2px 8px; border-radius: 4px; font-size: 0.8em;
    }}
    .controls {{
      position: fixed; bottom: 16px; right: 16px;
      display: flex; gap: 8px; z-index: 100;
    }}
    .controls button {{
      padding: 8px 14px; border: none; border-radius: 6px;
      background: #333; color: #eee; cursor: pointer; font-size: 1.1em;
    }}
    .controls button:hover {{ background: #555; }}
  </style>
</head>
<body>
  <h1>{title}</h1>
{pages}
  <div class="controls">
    <button onclick="window.scrollTo({{top:0,behavior:'smooth'}})">Top</button>
  </div>
</body>
</html>""".format(title=base_name, pages="\n".join(img_tags))
    html_path = folder / "index.html"
    html_path.write_text(html, encoding="utf-8")
    log_fn("Saved HTML viewer: {} ({} pages)".format(html_path, len(images)))


def export_cbz(images, output_path, log_fn=print):
    import zipfile
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_STORED) as zf:
        for i, img in enumerate(images):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=95)
            zf.writestr("page_{:03d}.jpg".format(i + 1), buf.getvalue())
    size_mb = Path(output_path).stat().st_size / (1024 * 1024)
    log_fn("Saved: {} ({} pages, {:.1f} MB)".format(output_path, len(images), size_mb))


def do_export(images, fmt_key, output_dir, base_name, log_fn=print):
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    base_name = sanitize_filename(base_name)
    if fmt_key == "pdf_single":
        export_pdf_single(images, str(Path(output_dir) / (base_name + ".pdf")), log_fn)
    elif fmt_key == "pdf_multi":
        export_pdf_multi(images, output_dir, base_name, log_fn)
    elif fmt_key == "jpg":
        export_images(images, output_dir, base_name, "jpg", log_fn)
    elif fmt_key == "png":
        export_images(images, output_dir, base_name, "png", log_fn)
    elif fmt_key == "docx":
        export_docx(images, str(Path(output_dir) / (base_name + ".docx")), log_fn)
    elif fmt_key == "html":
        export_html(images, output_dir, base_name, log_fn)
    elif fmt_key == "cbz":
        export_cbz(images, str(Path(output_dir) / (base_name + ".cbz")), log_fn)


def sanitize_filename(name):
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    return re.sub(r'\s+', ' ', name).strip()[:200]


# ── GUI ───────────────────────────────────────────────────────────────────────


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Web Image Extractor")
        self.geometry("860x780")
        self.minsize(720, 640)

        self._running = False
        self._cancel = False
        self._discovered_issues = []

        # Use native macOS theme — no custom colors that get ignored
        style = ttk.Style(self)
        # 'aqua' is default on macOS and renders properly
        style.configure("Hint.TLabel", font=("Helvetica", 11), foreground="gray")

        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self, padding=12)
        main.pack(fill="both", expand=True)

        # ── Tabs ──
        self.notebook = ttk.Notebook(main)
        self.notebook.pack(fill="x", pady=(0, 8))

        tab_single = ttk.Frame(self.notebook, padding=10)
        tab_batch = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_single, text="  Single Page  ")
        self.notebook.add(tab_batch, text="  Batch / Series  ")

        self._build_single_tab(tab_single)
        self._build_batch_tab(tab_batch)

        # ── Selectors ──
        sel = ttk.LabelFrame(main, text="  Selectors & Parameters  ", padding=10)
        sel.pack(fill="x", pady=(0, 8))

        r1 = ttk.Frame(sel)
        r1.pack(fill="x", pady=3)
        ttk.Label(r1, text="Container CSS:", width=16, anchor="w").pack(side="left")
        self.container_sel = ttk.Entry(r1)
        self.container_sel.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.container_sel.insert(0, "")

        r2 = ttk.Frame(sel)
        r2.pack(fill="x", pady=3)
        ttk.Label(r2, text="Image CSS:", width=16, anchor="w").pack(side="left")
        self.img_sel = ttk.Entry(r2)
        self.img_sel.pack(side="left", fill="x", expand=True, padx=(4, 0))

        r3 = ttk.Frame(sel)
        r3.pack(fill="x", pady=3)
        ttk.Label(r3, text="Link CSS (batch):", width=16, anchor="w").pack(side="left")
        self.link_sel = ttk.Entry(r3)
        self.link_sel.pack(side="left", fill="x", expand=True, padx=(4, 0))

        r4 = ttk.Frame(sel)
        r4.pack(fill="x", pady=3)
        ttk.Label(r4, text="Min img width:", width=16, anchor="w").pack(side="left")
        self.min_width = ttk.Entry(r4, width=8)
        self.min_width.insert(0, "100")
        self.min_width.pack(side="left", padx=(4, 20))
        ttk.Label(r4, text="Scroll pause (s):").pack(side="left")
        self.scroll_pause = ttk.Entry(r4, width=6)
        self.scroll_pause.insert(0, "0.5")
        self.scroll_pause.pack(side="left", padx=(4, 20))
        ttk.Label(r4, text="Method:").pack(side="left")
        self.method_var = tk.StringVar(value="auto")
        method_cb = ttk.Combobox(r4, textvariable=self.method_var,
                                  values=["auto", "selenium", "source"],
                                  state="readonly", width=10)
        method_cb.pack(side="left", padx=(4, 0))

        # ── Export format ──
        fmt_frame = ttk.Frame(sel)
        fmt_frame.pack(fill="x", pady=(6, 3))
        ttk.Label(fmt_frame, text="Export format:", width=16, anchor="w").pack(side="left")
        self.format_var = tk.StringVar(value="PDF (single file)")
        fmt_cb = ttk.Combobox(fmt_frame, textvariable=self.format_var,
                               values=EXPORT_FORMATS, state="readonly", width=22)
        fmt_cb.pack(side="left", padx=(4, 12))
        self.format_hint = ttk.Label(fmt_frame, text="All pages combined into one PDF",
                                      style="Hint.TLabel")
        self.format_hint.pack(side="left")
        self.format_var.trace_add("write", self._update_format_hint)

        # ── Output dir ──
        r_out = ttk.Frame(sel)
        r_out.pack(fill="x", pady=(3, 0))
        ttk.Label(r_out, text="Output dir:", width=16, anchor="w").pack(side="left")
        self.output_dir = ttk.Entry(r_out)
        self.output_dir.insert(0, str(Path.cwd() / "output"))
        self.output_dir.pack(side="left", fill="x", expand=True, padx=(4, 4))
        ttk.Button(r_out, text="Browse", command=self._browse_dir).pack(side="left")

        # ── Action row ──
        act = ttk.Frame(main)
        act.pack(fill="x", pady=8)
        self.start_btn = ttk.Button(act, text="  Start Extraction  ",
                                     command=self._on_start)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.cancel_btn = ttk.Button(act, text="Cancel", command=self._on_cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=(0, 12))
        self.progress = ttk.Progressbar(act, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True)

        # ── Log ──
        self.log_box = scrolledtext.ScrolledText(
            main, height=12,
            font=("Menlo", 11), relief="sunken", borderwidth=1, padx=8, pady=8,
            wrap="word"
        )
        self.log_box.pack(fill="both", expand=True, pady=(4, 0))
        self.log_box.configure(state="disabled")

        # Welcome message
        self._log("Web Image Extractor ready.")
        self._log("Tip: Paste a URL and click 'Auto-detect' to find the right selectors.")
        if not HAS_SELENIUM:
            self._log("[!] selenium not found: pip install selenium")
        elif not HAS_WDM:
            self._log("[!] webdriver-manager not found: pip install webdriver-manager")
            self._log("    (needed to auto-match ChromeDriver to your Chrome version)")
        if not HAS_DOCX:
            self._log("[!] python-docx not found. DOCX export disabled: pip install python-docx")

    def _build_single_tab(self, parent):
        ttk.Label(parent, text="Page URL:").pack(anchor="w")
        r = ttk.Frame(parent)
        r.pack(fill="x", pady=(4, 0))
        self.single_url = ttk.Entry(r)
        self.single_url.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(r, text="Auto-detect", command=self._on_autodetect).pack(side="left")
        self.detect_label = ttk.Label(parent, text="", style="Hint.TLabel")
        self.detect_label.pack(anchor="w", pady=(2, 0))

    def _build_batch_tab(self, parent):
        ttk.Label(parent, text="Series URL:").pack(anchor="w")
        r1 = ttk.Frame(parent)
        r1.pack(fill="x", pady=(4, 6))
        self.series_url = ttk.Entry(r1)
        self.series_url.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(r1, text="Auto-detect", command=self._on_batch_autodetect).pack(side="left")

        r2 = ttk.Frame(parent)
        r2.pack(fill="x", pady=(0, 4))
        ttk.Label(r2, text="Issue range:").pack(side="left")
        self.issue_range = ttk.Entry(r2, width=10)
        self.issue_range.pack(side="left", padx=(4, 16))
        ttk.Label(r2, text="Delay (s):").pack(side="left")
        self.batch_delay = ttk.Entry(r2, width=6)
        self.batch_delay.insert(0, "2")
        self.batch_delay.pack(side="left", padx=(4, 16))
        ttk.Label(r2, text="URL suffix:").pack(side="left")
        self.url_suffix = ttk.Entry(r2, width=20)
        self.url_suffix.pack(side="left", padx=(4, 0))

        r3 = ttk.Frame(parent)
        r3.pack(fill="x", pady=(4, 0))
        ttk.Button(r3, text="Discover Issues", command=self._on_discover).pack(side="left")
        self.issue_count_label = ttk.Label(r3, text="")
        self.issue_count_label.pack(side="left", padx=10)
        self.batch_detect_label = ttk.Label(parent, text="", style="Hint.TLabel")
        self.batch_detect_label.pack(anchor="w", pady=(4, 0))

    def _update_format_hint(self, *_):
        hint = FORMAT_HINTS.get(self.format_var.get(), "")
        self.format_hint.configure(text=hint)

    def _browse_dir(self):
        d = filedialog.askdirectory()
        if d:
            self.output_dir.delete(0, "end")
            self.output_dir.insert(0, d)

    def _log(self, msg):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_progress(self, fraction):
        self.progress["value"] = fraction * 100

    def _get_params(self):
        return {
            "container": self.container_sel.get().strip(),
            "img_sel": self.img_sel.get().strip() or "img",
            "link_sel": self.link_sel.get().strip(),
            "min_width": int(self.min_width.get() or 100),
            "scroll_pause": float(self.scroll_pause.get() or 0.5),
            "method": self.method_var.get(),
            "output_dir": self.output_dir.get().strip(),
            "format": FORMAT_KEYS[self.format_var.get()],
        }

    def _set_running(self, running):
        self._running = running
        self._cancel = False
        self.start_btn.configure(state="disabled" if running else "normal")
        self.cancel_btn.configure(state="normal" if running else "disabled")

    def _on_cancel(self):
        self._cancel = True
        self._log("[!] Cancellation requested...")

    def _on_autodetect(self):
        url = self.single_url.get().strip()
        if not url:
            messagebox.showwarning("Input required", "Enter a page URL first.")
            return
        if not HAS_SELENIUM:
            messagebox.showwarning("Selenium required", "Auto-detect needs selenium.")
            return

        self.detect_label.configure(text="Detecting... (launching browser)")

        def run():
            try:
                result = detect_page_selectors(url, log_fn=self._log)
                # Fill in detected selectors
                if result["container"]:
                    self.container_sel.delete(0, "end")
                    self.container_sel.insert(0, result["container"])
                self.img_sel.delete(0, "end")
                self.img_sel.insert(0, result["img_sel"])

                self.detect_label.configure(
                    text="Detected: {} images in '{}'".format(
                        result["image_count"], result["container"] or "page"))

                # Log select/dropdown options found on the page
                if result["selects"]:
                    self._log("Page dropdowns found:")
                    for s in result["selects"]:
                        self._log("  {} -> {}".format(
                            s["name"] or "(unnamed)", ", ".join(s["options"][:10])))
            except Exception as e:
                self._log("[!] Auto-detect failed: {}".format(e))
                self.detect_label.configure(text="Detection failed")

        threading.Thread(target=run, daemon=True).start()

    def _on_batch_autodetect(self):
        url = self.series_url.get().strip()
        if not url:
            messagebox.showwarning("Input required", "Enter a series URL first.")
            return
        if not HAS_SELENIUM:
            messagebox.showwarning("Selenium required", "Auto-detect needs selenium.")
            return

        self.batch_detect_label.configure(text="Auto-detecting... (this takes ~30s)")

        def run():
            try:
                # Step 1: Discover issues from series page
                self._log("Step 1/3: Discovering issues...")
                session = requests.Session()
                session.headers["User-Agent"] = (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

                # Try common link selectors to find the best one
                best_sel = ""
                best_issues = []
                for sel in ["table.listing a", ".chapter-list a", ".list-chapter a",
                            "#chapterlist a", ".chapters a", ".issue-list a", ""]:
                    issues = discover_issues(url, sel, session, log_fn=lambda m: None)
                    if len(issues) > len(best_issues):
                        best_issues = issues
                        best_sel = sel

                if best_sel:
                    self.link_sel.delete(0, "end")
                    self.link_sel.insert(0, best_sel)
                    self._log("  Link selector: '{}' ({} issues)".format(best_sel, len(best_issues)))

                self._discovered_issues = best_issues
                self.issue_count_label.configure(
                    text="{} issues found".format(len(best_issues)))

                for i, iss in enumerate(best_issues, 1):
                    num = _extract_issue_number(iss["title"])
                    num_str = " (#{})".format(num) if num is not None else ""
                    self._log("  {:3d}. {}{}".format(i, iss["title"], num_str))

                if not best_issues:
                    self.batch_detect_label.configure(text="No issues found")
                    return

                # Step 2: Open the first issue page to detect selectors
                self._log("\nStep 2/3: Detecting selectors from first issue...")
                first_url = best_issues[0]["url"]
                result = detect_page_selectors(first_url, log_fn=self._log)

                if result["container"]:
                    self.container_sel.delete(0, "end")
                    self.container_sel.insert(0, result["container"])
                self.img_sel.delete(0, "end")
                self.img_sel.insert(0, result["img_sel"])

                # Step 3: Detect URL suffix from page dropdowns
                self._log("\nStep 3/3: Detecting URL parameters...")
                suffix_parts = []
                for s in result.get("selects", []):
                    name = (s.get("name") or "").lower()
                    opts = s.get("options", [])
                    # Auto-select quality
                    if "quality" in name:
                        for opt in opts:
                            if "high" in opt.lower():
                                suffix_parts.append("quality=hq")
                                self._log("  Quality: High quality")
                                break
                    # Auto-select reading mode (page-by-page for reliability)
                    if "readtype" in name or "reading" in name:
                        suffix_parts.append("readType=0")
                        self._log("  Reading mode: Page-by-page (most reliable)")
                    # Log other dropdowns
                    if name and "quality" not in name and "readtype" not in name:
                        self._log("  Dropdown '{}': {}".format(
                            name, ", ".join(opts[:8])))

                if suffix_parts:
                    suffix = "&".join(suffix_parts)
                    self.url_suffix.delete(0, "end")
                    self.url_suffix.insert(0, "&" + suffix)

                # Set issue range
                nums = [_extract_issue_number(i["title"]) for i in best_issues]
                nums = [n for n in nums if n is not None]
                if nums:
                    range_str = "{}-{}".format(min(nums), max(nums))
                    self.issue_range.delete(0, "end")
                    self.issue_range.insert(0, range_str)
                    self._log("  Issue range: {}".format(range_str))

                self.batch_detect_label.configure(
                    text="Done! {} issues, container='{}', {} images on first page".format(
                        len(best_issues),
                        result["container"] or "page",
                        result["image_count"]))
                self._log("\nAuto-detect complete. Review settings and click 'Start Extraction'.")

            except Exception as e:
                self._log("[!] Auto-detect failed: {}".format(e))
                self.batch_detect_label.configure(text="Detection failed")

        threading.Thread(target=run, daemon=True).start()

    def _on_discover(self):
        url = self.series_url.get().strip()
        if not url:
            messagebox.showwarning("Input required", "Enter a series URL first.")
            return

        def run():
            try:
                session = requests.Session()
                session.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                params = self._get_params()
                issues = discover_issues(url, params["link_sel"], session, log_fn=self._log)
                self._discovered_issues = issues
                self.issue_count_label.configure(text="{} issues found".format(len(issues)))
                for i, iss in enumerate(issues, 1):
                    num = _extract_issue_number(iss["title"])
                    num_str = " (#{})".format(num) if num is not None else ""
                    self._log("  {:3d}. {}{}".format(i, iss["title"], num_str))
            except Exception as e:
                self._log("[!] Error: {}".format(e))

        threading.Thread(target=run, daemon=True).start()

    def _on_start(self):
        tab_idx = self.notebook.index(self.notebook.select())
        if tab_idx == 0:
            url = self.single_url.get().strip()
            if not url:
                messagebox.showwarning("Input required", "Enter a page URL.")
                return
            self._set_running(True)
            threading.Thread(target=self._run_single, args=(url,), daemon=True).start()
        else:
            url = self.series_url.get().strip()
            if not url:
                messagebox.showwarning("Input required", "Enter a series URL.")
                return
            self._set_running(True)
            threading.Thread(target=self._run_batch, args=(url,), daemon=True).start()

    def _extract_images(self, url, params):
        method = params["method"]
        image_urls = []
        if method in ("auto", "selenium") and HAS_SELENIUM:
            try:
                image_urls = extract_images_selenium(
                    url, params["container"], params["img_sel"],
                    params["min_width"], params["scroll_pause"], log_fn=self._log)
            except Exception as e:
                self._log("Selenium failed: {}".format(e))
                if method == "selenium":
                    return []
        if not image_urls and method in ("auto", "source"):
            session = requests.Session()
            session.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            image_urls = extract_images_source(
                url, params["container"], params["img_sel"], session, log_fn=self._log)
        return image_urls

    def _derive_name(self, url):
        parts = [p for p in url.split("/") if p and "?" not in p and "http" not in p]
        return sanitize_filename("_".join(parts[-2:]) if len(parts) >= 2 else "output")

    def _run_single(self, url):
        try:
            params = self._get_params()
            self._log("\n" + "=" * 50)
            self._log("Extracting: " + url)
            self._set_progress(0.1)

            image_urls = self._extract_images(url, params)
            if not image_urls:
                self._log("No images found!")
                return

            self._set_progress(0.3)
            self._log("Downloading {} images...".format(len(image_urls)))
            images = download_images(image_urls, referer=url, log_fn=self._log)

            self._set_progress(0.8)
            name = self._derive_name(url)
            self._log("Exporting as {}...".format(self.format_var.get()))
            do_export(images, params["format"], params["output_dir"], name, log_fn=self._log)

            self._set_progress(1.0)
            self._log("Done!")
        except Exception as e:
            self._log("[!] Error: {}".format(e))
        finally:
            self._set_running(False)

    def _run_batch(self, series_url):
        try:
            params = self._get_params()
            delay = float(self.batch_delay.get() or 2)
            suffix = self.url_suffix.get().strip()
            range_str = self.issue_range.get().strip()

            if not self._discovered_issues:
                session = requests.Session()
                session.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                self._discovered_issues = discover_issues(
                    series_url, params["link_sel"], session, log_fn=self._log)

            issues = list(self._discovered_issues)

            if range_str:
                m = re.match(r'(\d+)(?:\s*[-:]\s*(\d+))?', range_str)
                if m:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else start
                    filtered = []
                    for iss in issues:
                        n = _extract_issue_number(iss["title"])
                        if n is not None and start <= n <= end:
                            filtered.append(iss)
                    issues = filtered
                    self._log("Filtered to {} issues (range {}-{})".format(len(issues), start, end))

            if not issues:
                self._log("No issues to process!")
                return

            successes = 0
            for idx, issue in enumerate(issues):
                if self._cancel:
                    self._log("[!] Cancelled.")
                    break

                self._set_progress(idx / len(issues))
                url = issue["url"]
                if suffix:
                    sep = "&" if "?" in url else "?"
                    url += sep + suffix.lstrip("&?")

                title = sanitize_filename(issue["title"])
                base_name = "{:03d}_{}".format(idx + 1, title)

                self._log("\n" + "=" * 50)
                self._log("[{}/{}] {}".format(idx + 1, len(issues), issue["title"]))

                image_urls = self._extract_images(url, params)
                if not image_urls:
                    self._log("No images found, skipping.")
                    continue

                images = download_images(image_urls, referer=url, log_fn=self._log)
                if images:
                    self._log("Exporting as {}...".format(self.format_var.get()))
                    do_export(images, params["format"], params["output_dir"],
                              base_name, log_fn=self._log)
                    successes += 1

                if idx < len(issues) - 1:
                    self._log("Waiting {}s...".format(delay))
                    time.sleep(delay)

            self._set_progress(1.0)
            self._log("\nDone! {}/{} succeeded.".format(successes, len(issues)))
            self._log("Output: {}".format(params["output_dir"]))
        except Exception as e:
            self._log("[!] Error: {}".format(e))
        finally:
            self._set_running(False)


if __name__ == "__main__":
    app = App()
    app.mainloop()
