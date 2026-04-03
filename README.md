# Web Image Extractor

A Python GUI tool that extracts images from web pages and exports them to multiple formats. Handles JavaScript-rendered pages with lazy-loaded images, obfuscated URLs, and CORS restrictions.

## Features

- **Two modes**: Single page extraction or batch/series processing
- **Auto-detect**: Automatically identifies image containers and selectors on any page
- **Lazy-load handling**: Scrolls through pages to trigger lazy-loaded images via headless Chrome
- **Multiple export formats**:
  - PDF (single file with all pages)
  - PDF (one file per page)
  - JPG folder (high-quality)
  - PNG folder (lossless)
  - DOCX (Word document, one image per page)
  - HTML (offline viewer with dark theme)
  - CBZ (Comic Book ZIP archive)
- **Batch processing**: Discover all issues/chapters from a series page, filter by range, and extract them all
- **Smart issue detection**: Correctly parses issue numbers from titles like "Series Name (2022) Issue #49"
- **Skip existing**: Resumes interrupted batch jobs by skipping already-exported files

## Screenshots

<!-- Add screenshots of the GUI here -->

## Requirements

- Python 3.9+
- Google Chrome browser installed
- Dependencies (see installation)

## Installation

```bash
git clone https://github.com/cristianonescu/web-image-extractor.git
cd web-image-extractor

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate  # macOS/Linux
# .venv\Scripts\activate   # Windows

# Install dependencies
pip install -r requirements.txt
```

## Usage

### GUI Application

```bash
# Quick launch (recommended)
./run.sh

# Or manually
source .venv/bin/activate
python3 gui_extract.py
```

#### Single Page Mode

1. Select the **Single Page** tab
2. Paste the page URL
3. Click **Auto-detect** to automatically find the image container and selectors
4. Choose your export format
5. Click **Start Extraction**

#### Batch / Series Mode

1. Select the **Batch / Series** tab
2. Paste the series/listing page URL
3. Click **Discover Issues** to find all available issues/chapters
4. Optionally set an issue range (e.g., `1-10`) and URL suffix (e.g., `&quality=hq`)
5. Choose your export format
6. Click **Start Extraction**

### CLI Usage

#### Single page

```bash
python3 extract-to-pdf.py "https://example.com/reader/issue-1" \
  --output issue-1.pdf \
  --method selenium
```

#### Batch extraction

```bash
# List all issues (dry run)
python3 batch-extract.py --series "https://example.com/series/name" --dry-run

# Extract issues 1-10 as PDFs
python3 batch-extract.py --series "https://example.com/series/name" \
  --range 1-10 \
  --output-dir ./pdfs \
  --quality hq
```

## Quick Start Examples

### Example: Comic reader site with lazy-loaded images

**Single Page:**

| Field | Value |
|-------|-------|
| Page URL | `https://example.com/comic/SeriesName/Issue-1?id=12345` |
| Container CSS | `#divImage` |
| Image CSS | `img` |
| Min img width | `100` |
| Scroll pause | `0.5` |
| Method | `auto` |

**Batch / Series:**

| Field | Value |
|-------|-------|
| Series URL | `https://example.com/comic/SeriesName/` |
| Link CSS (batch) | `table.listing a` |
| Issue range | `1-10` (or leave blank for all) |
| Delay (s) | `2` |
| URL suffix | `&quality=hq&readType=1` |
| Container CSS | `#divImage` |
| Image CSS | `img` |

> **Tip:** The `readType=1` suffix sets "All pages" mode so all images load on a single page. The `quality=hq` suffix requests high-quality images.

### Example: Manga reader site

| Field | Value |
|-------|-------|
| Container CSS | `.reading-content` or `.chapter-content` |
| Image CSS | `img` |
| Link CSS (batch) | `.chapter-list a` or `#chapterlist a` |
| URL suffix | _(usually not needed)_ |

### Example: Unknown site

1. Paste the URL in **Single Page** mode
2. Click **Auto-detect** — the tool will launch a headless browser, scroll the page, and find the correct container and image count
3. Review the detected selectors in the log and adjust if needed
4. Click **Start Extraction**

## Configuration

### Selectors

| Field | Description | Example |
|-------|-------------|---------|
| Container CSS | Parent element holding the images | `#divImage`, `.reader-content` |
| Image CSS | Selector for image elements | `img` (default) |
| Link CSS (batch) | Selector for issue/chapter links on series page | `table.listing a` |

### Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| Min img width | 100 | Minimum pixel width to filter out icons/placeholders |
| Scroll pause | 0.5 | Seconds to wait between scroll steps for lazy loading |
| Method | auto | `auto` (tries selenium, falls back to source), `selenium`, or `source` |
| Delay | 2 | Seconds between issues in batch mode |

### Extraction Methods

- **selenium** (recommended): Launches a headless Chrome browser to fully render the page, execute JavaScript, and collect decoded image URLs. Required for sites that use JS-based image loading, obfuscation, or lazy loading.
- **source**: Parses the raw HTML source for `<img>` tags and script-embedded URLs. Faster but only works on static pages where image URLs are directly in the HTML.
- **auto**: Tries selenium first, falls back to source parsing if selenium fails.

## How It Works

1. **Page loading**: A headless Chrome browser loads the target URL and waits for JavaScript to execute
2. **Lazy-load triggering**: The browser scrolls through the entire page to trigger lazy-loaded images
3. **URL collection**: After all images are loaded, their final `src` attributes are collected from the DOM
4. **Download**: Images are downloaded via direct HTTP requests (bypassing browser CORS restrictions) with proper referer headers
5. **Export**: Downloaded images are assembled into the chosen output format

## Project Structure

```
.
├── gui_extract.py      # GUI application (tkinter)
├── extract-to-pdf.py   # CLI single-page extractor
├── batch-extract.py    # CLI batch/series extractor
├── run.sh              # Quick launcher (activates venv automatically)
├── requirements.txt    # Python dependencies
├── .gitignore
└── README.md
```

## Dependencies

| Package | Purpose |
|---------|---------|
| selenium | Headless Chrome browser automation |
| webdriver-manager | Auto-downloads matching ChromeDriver version |
| requests | HTTP image downloads |
| beautifulsoup4 | HTML parsing for source fallback |
| Pillow | Image processing and PDF/image export |
| python-docx | DOCX export |

## Troubleshooting

### ChromeDriver version mismatch

If you see `session not created: This version of ChromeDriver only supports Chrome version X`, make sure `webdriver-manager` is installed:

```bash
pip install webdriver-manager
```

It automatically downloads the ChromeDriver version matching your installed Chrome.

### No images found (source method)

Many sites load images via JavaScript. Switch to the `selenium` method or use `auto` (default).

### Images are placeholders (1x1 pixels)

Increase the **scroll pause** time to give lazy-loaded images more time to load. Try 1.0 or 1.5 seconds.

### CORS / download errors

The tool downloads images server-side via `requests`, bypassing browser CORS. If downloads fail, the site may require specific cookies or headers. Try loading the page in the GUI with selenium method first.

## License

MIT

## Disclaimer

This tool is intended for extracting images from web pages you have permission to access. Respect copyright laws and website terms of service. The authors are not responsible for misuse.
