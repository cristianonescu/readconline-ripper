#!/usr/bin/env python3
"""
Batch extraction: discover all issue/chapter URLs from a series page
and extract each one to PDF.

Requirements:
    pip install requests beautifulsoup4 Pillow selenium

Usage:
    # Extract a single URL
    python batch-extract.py --url <page-url>

    # Extract all issues from a series/listing page
    python batch-extract.py --series <series-url> [--output-dir ./pdfs]

    # Extract a range of issues
    python batch-extract.py --series <series-url> --range 1-10
"""

import argparse
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from extract_to_pdf import (
    download_images,
    extract_images_from_source,
    extract_images_with_selenium,
    images_to_pdf,
    HAS_SELENIUM,
)


def discover_issue_urls(series_url: str, session: requests.Session) -> list[dict]:
    """
    Given a series/listing page URL, find all issue/chapter links.
    Returns a list of {title, url} dicts in order.
    """
    print(f"[*] Discovering issues from: {series_url}")
    resp = session.get(series_url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    issues = []

    # Strategy 1: Look for common listing patterns
    # Many comic/manga readers use a table or list of links
    link_selectors = [
        "table.listing a",          # readcomiconline-style
        ".chapter-list a",          # manga reader style
        ".list-chapter a",
        ".episode-list a",
        "#chapterlist a",
        ".chapters a",
        "ul.chapter-list a",
        ".issue-list a",
    ]

    links = []
    for selector in link_selectors:
        links = soup.select(selector)
        if links:
            break

    if not links:
        # Fallback: find all links that look like issue/chapter URLs
        all_links = soup.find_all("a", href=True)
        pattern = re.compile(r'(issue|chapter|episode|page)[\s\-_/]?\d', re.IGNORECASE)
        links = [a for a in all_links if pattern.search(a.get("href", "") + a.get_text())]

    seen_urls = set()
    for link in links:
        href = link.get("href", "")
        full_url = urljoin(series_url, href)
        title = link.get_text(strip=True) or href.split("/")[-1]

        if full_url not in seen_urls:
            seen_urls.add(full_url)
            issues.append({"title": title, "url": full_url})

    # Reverse if they're in newest-first order (common pattern)
    # Heuristic: if first title has higher number than last, reverse
    if len(issues) >= 2:
        first_num = extract_issue_number(issues[0]["title"])
        last_num = extract_issue_number(issues[-1]["title"])
        if first_num is not None and last_num is not None and first_num > last_num:
            issues.reverse()

    print(f"[*] Found {len(issues)} issues/chapters")
    return issues


def extract_issue_number(title: str) -> int | None:
    """Extract a numeric issue/chapter number from a title string."""
    match = re.search(r'#?(\d+)', title)
    return int(match.group(1)) if match else None


def filter_by_range(issues: list[dict], range_str: str) -> list[dict]:
    """
    Filter issues by a range string like "1-10", "5", "3-7".
    Matches against the issue number found in the title.
    """
    match = re.match(r'(\d+)(?:\s*-\s*(\d+))?', range_str)
    if not match:
        print(f"[!] Invalid range: {range_str}")
        return issues

    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else start

    filtered = []
    for issue in issues:
        num = extract_issue_number(issue["title"])
        if num is not None and start <= num <= end:
            filtered.append(issue)

    print(f"[*] Filtered to {len(filtered)} issues (range {start}-{end})")
    return filtered


def sanitize_filename(name: str) -> str:
    """Create a safe filename from a string."""
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name[:200]  # Limit length


def process_single_issue(url: str, output_path: str, method: str = "auto", scroll_pause: float = 0.5):
    """Extract images from a single page and save as PDF."""
    image_urls = []

    if method in ("auto", "selenium") and HAS_SELENIUM:
        try:
            image_urls = extract_images_with_selenium(url, scroll_pause)
        except Exception as e:
            if method == "selenium":
                print(f"[!] Selenium failed: {e}")
                return False
            print(f"[*] Selenium failed, falling back to source parsing...")

    if not image_urls and method in ("auto", "source"):
        session = requests.Session()
        session.headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        image_urls = extract_images_from_source(url, session)

    if not image_urls:
        print(f"[!] No images found for: {url}")
        return False

    print(f"[*] Downloading {len(image_urls)} images...")
    images = download_images(image_urls, referer=url)

    if not images:
        print(f"[!] No images downloaded for: {url}")
        return False

    images_to_pdf(images, output_path)
    return True


def main():
    parser = argparse.ArgumentParser(description="Batch extract images to PDF")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--url", help="Single page URL to extract")
    group.add_argument("--series", help="Series/listing page URL to discover all issues")

    parser.add_argument("--output-dir", "-d", default="./pdfs", help="Output directory (default: ./pdfs)")
    parser.add_argument("--output", "-o", help="Output filename (single URL mode only)")
    parser.add_argument("--range", "-r", help="Issue range to extract, e.g. '1-10' or '5'")
    parser.add_argument(
        "--method",
        choices=["selenium", "source", "auto"],
        default="auto",
        help="Extraction method (default: auto)",
    )
    parser.add_argument("--scroll-pause", type=float, default=0.5, help="Scroll pause seconds")
    parser.add_argument("--delay", type=float, default=2.0, help="Delay between issues in batch mode (seconds)")
    parser.add_argument("--dry-run", action="store_true", help="Only list discovered issues, don't download")
    parser.add_argument("--quality", default=None, help="Quality parameter to append to URLs (e.g. 'hq')")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.url:
        # Single URL mode
        output = args.output or str(output_dir / "output.pdf")
        success = process_single_issue(args.url, output, args.method, args.scroll_pause)
        sys.exit(0 if success else 1)

    # Series/batch mode
    session = requests.Session()
    session.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )

    issues = discover_issue_urls(args.series, session)

    if not issues:
        print("[!] No issues found. The series page structure may not be supported.")
        sys.exit(1)

    if args.range:
        issues = filter_by_range(issues, args.range)

    # Apply quality parameter if specified
    if args.quality:
        for issue in issues:
            sep = "&" if "?" in issue["url"] else "?"
            if "quality=" not in issue["url"]:
                issue["url"] += f"{sep}quality={args.quality}"

    # List issues
    print(f"\n{'='*60}")
    print(f"Issues to process: {len(issues)}")
    print(f"{'='*60}")
    for i, issue in enumerate(issues, 1):
        print(f"  {i:3d}. {issue['title']}")
        print(f"       {issue['url']}")

    if args.dry_run:
        print("\n[*] Dry run complete.")
        sys.exit(0)

    # Process each issue
    print(f"\n{'='*60}")
    successes = 0
    failures = 0

    for i, issue in enumerate(issues, 1):
        title = sanitize_filename(issue["title"])
        output_path = str(output_dir / f"{i:03d}_{title}.pdf")

        if Path(output_path).exists():
            print(f"\n[*] Skipping (already exists): {output_path}")
            successes += 1
            continue

        print(f"\n{'='*60}")
        print(f"[*] Processing {i}/{len(issues)}: {issue['title']}")
        print(f"{'='*60}")

        success = process_single_issue(issue["url"], output_path, args.method, args.scroll_pause)

        if success:
            successes += 1
        else:
            failures += 1

        # Be polite: wait between requests
        if i < len(issues):
            print(f"[*] Waiting {args.delay}s before next issue...")
            time.sleep(args.delay)

    print(f"\n{'='*60}")
    print(f"[+] Done! {successes} succeeded, {failures} failed")
    print(f"[+] Output directory: {output_dir}")


if __name__ == "__main__":
    main()
