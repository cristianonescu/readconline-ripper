# Web Image Extractor

A Python GUI tool that extracts images from web pages and exports them to multiple formats. Handles JavaScript-rendered pages with lazy-loaded images, obfuscated URLs, and CORS restrictions.

## Features

- **Two modes**: Single page extraction or batch/series processing
- **Auto-detect (both modes)**: One-click detection of image containers, selectors, URL parameters, and issue lists — no manual configuration needed
- **Page-by-page extraction** (primary): Navigates each page individually via the page selector dropdown — no lazy-loading issues, no skipped pages
- **All-pages fallback**: For sites without a page selector, detects and calls the page's JS image loader directly, with scroll-based triggering as a last resort
- **Ad blocking**: Automatically dismisses popups, removes ad overlays/iframes, and clears blocking elements before extraction
- **Multi-server support**: Auto-switches to the best CDN server to avoid 403 errors
- **Browser cookie forwarding**: Passes the browser session's cookies and user-agent to image downloads for authenticated CDNs
- **Multiple export formats**:
  - PDF (single file with all pages)
  - PDF (one file per page)
  - JPG folder (high-quality)
  - PNG folder (lossless)
  - DOCX (Word document, one image per page)
  - HTML (offline viewer with dark theme)
  - CBZ (Comic Book ZIP archive)
- **Batch processing**: Discover all issues/chapters directly from the series page listing, filter by range, and extract them all
- **Parallel batch processing**: Download and convert multiple issues simultaneously with configurable worker count (1-8)
- **Segmented progress bar**: Visual batch progress with one color-coded segment per issue — green (done), blue (in progress), red (failed), gray (pending/skipped). Hover any segment to see the issue title and status
- **Quality selector**: Choose between High and Low quality from a dropdown
- **Smart issue detection**: Correctly parses issue numbers from titles like "Series Name (2022) Issue #49", preserves the page's original listing order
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

#### Batch / Series Mode (Auto-detect)

The easiest way — one click configures everything:

1. Select the **Batch / Series** tab
2. Paste the series/listing page URL
3. Click **Auto-detect** (~30s) — this will:
   - Discover all issues/chapters directly from the page listing and auto-fill **Link CSS**
   - Open the first issue to detect **Container CSS** and **Image CSS**
   - Detect quality options and set the **Quality** dropdown
   - Reading mode is set to page-by-page automatically for reliability
4. Review the auto-filled settings in the log, adjust if needed
5. Select **Quality** (High/Low) and **Parallel workers** (1-8)
6. Choose your export format
7. Click **Start Extraction** — the segmented progress bar will show real-time status for each issue

#### Batch / Series Mode (Manual)

If auto-detect doesn't work for your site:

1. Select the **Batch / Series** tab
2. Paste the series/listing page URL
3. Click **Discover Issues** to find all available issues/chapters
4. Manually fill in **Container CSS**, **Link CSS**, and optionally **URL suffix**
5. Select **Quality** and **Parallel workers**
6. Optionally set an issue range (e.g., `1-10`)
7. Choose your export format
8. Click **Start Extraction**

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
| Issue range | leave blank for all, or e.g. `1-10` |
| Container CSS | `#divImage` |
| Image CSS | `img` |
| Quality | `High quality` (dropdown) |
| Parallel workers | `3` (1-8) |

> **Tip:** The tool automatically uses page-by-page mode for reliable extraction. Quality is set via the dropdown — no need to add it to the URL suffix. The issue list comes directly from the series page, so you get exactly what the site has.

### Example: Manga reader site

| Field | Value |
|-------|-------|
| Container CSS | `.reading-content` or `.chapter-content` |
| Image CSS | `img` |
| Link CSS (batch) | `.chapter-list a` or `#chapterlist a` |
| URL suffix | _(usually not needed)_ |

### Example: Unknown site (Single Page)

1. Paste the URL in **Single Page** mode
2. Click **Auto-detect** — the tool will launch a headless browser, scroll the page, and find the correct container and image count
3. Review the detected selectors in the log and adjust if needed
4. Click **Start Extraction**

### Example: Unknown site (Batch)

1. Paste the series URL in **Batch / Series** mode
2. Click **Auto-detect** — the tool will discover issues, open the first one, detect all selectors, quality settings, and reading mode
3. All fields are auto-filled — review the log and adjust if needed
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
| Quality | High quality | Image quality level — `High quality` or `Low quality` |
| Parallel workers | 3 | Number of issues to process simultaneously in batch mode (1-8) |
| Min img width | 100 | Minimum pixel width to filter out icons/placeholders |
| Scroll pause | 0.5 | Seconds to wait between scroll steps for lazy loading |
| Method | auto | `auto` (tries selenium, falls back to source), `selenium`, or `source` |

### Extraction Methods

- **selenium** (recommended): Launches a headless Chrome browser to fully render the page, execute JavaScript, and collect decoded image URLs. Required for sites that use JS-based image loading, obfuscation, or lazy loading.
- **source**: Parses the raw HTML source for `<img>` tags and script-embedded URLs. Faster but only works on static pages where image URLs are directly in the HTML.
- **auto**: Tries selenium first, falls back to source parsing if selenium fails.

## How It Works

1. **Page loading**: A headless Chrome browser loads the target URL in page-by-page mode (`readType=0`) and waits for JavaScript to execute
2. **Ad removal**: Iframes, overlay divs, popup modals, and ad containers are removed from the DOM
3. **Server selection**: If the page offers multiple CDN servers, the tool switches to the most reliable one (avoiding servers that return 403 errors)
4. **Page-by-page extraction** (primary): The tool reads the page selector dropdown to get the total page count, then iterates through each page collecting one image at a time. Each page loads a single full-resolution image with no lazy-loading complications. Failed pages are retried automatically
5. **All-pages fallback**: For sites without a page selector, the tool falls back to loading all images at once by calling the page's own lazy-loading function (e.g., `LoadNextPages()`) directly, bypassing scroll-position checks. Falls back further to simulated scrolling
6. **Download**: Images are downloaded via direct HTTP requests using the browser's cookies, user-agent, and referer headers to avoid authentication failures
7. **Retry logic**: Failed downloads (403, timeouts) are retried with alternate referer headers
8. **Export**: Downloaded images are assembled into the chosen output format
9. **Parallel batch** (batch mode): Multiple issues are processed simultaneously using a thread pool. Each issue gets its own headless Chrome instance. The segmented progress bar updates in real time — each segment turns blue when a worker starts an issue, green on success, or red on failure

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

### Only a few images extracted (rest are placeholders)

The tool now uses page-by-page mode by default, which avoids most lazy-loading issues. If you still get incomplete results:
- Make sure the URL doesn't force `readType=1` — the tool will auto-switch to `readType=0` but a conflicting URL suffix could interfere
- Increase the **scroll pause** to 1.0 or 1.5 seconds for the all-pages fallback
- The site may use a page selector the tool doesn't recognize yet — open an issue with the URL

### 403 Forbidden on image downloads

The tool auto-switches to Server 1 and forwards browser cookies. If downloads still fail:
- The CDN may have rate limiting — reduce **parallel workers** to 1-2
- Try again later, as some CDNs use temporary IP-based blocks

### Ads or popups blocking extraction

The tool removes ads automatically, but aggressive sites may still interfere. If extraction returns very few images, the tool will automatically retry with a page reload. If it still fails, try running the same issue again — ad injection can be intermittent.

## License

MIT

## Disclaimer

This tool is intended for extracting images from web pages you have permission to access. Respect copyright laws and website terms of service. The authors are not responsible for misuse.
