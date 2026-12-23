import os
import sys
import logging
import re
import subprocess
import keyring
import smtplib
from pathlib import Path
from typing import Callable, Protocol, cast
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email import encoders

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class LocatorLike(Protocol):
    @property
    def first(self) -> "LocatorLike": ...

    def count(self) -> int: ...
    def fill(self, value: str) -> None: ...
    def click(self) -> None: ...
    def type(self, text: str, *, delay: float | None = None) -> None: ...


class DownloadLike(Protocol):
    def path(self) -> str | None: ...


class DownloadInfoLike(Protocol):
    @property
    def value(self) -> DownloadLike: ...


class DownloadWaiterLike(Protocol):
    def __enter__(self) -> DownloadInfoLike: ...
    def __exit__(self, exc_type: object, exc: object, tb: object) -> None: ...


class PageLike(Protocol):
    @property
    def url(self) -> str: ...

    def goto(self, url: str, wait_until: str, timeout: int) -> None: ...
    def locator(self, selector: str) -> LocatorLike: ...
    def wait_for_load_state(self, state: str, timeout: int) -> None: ...
    def wait_for_selector(self, selector: str, timeout: int = 30000, state: str = "visible") -> None: ...
    def content(self) -> str: ...
    def expect_download(self, timeout: int) -> DownloadWaiterLike: ...


class BrowserContextLike(Protocol):
    def new_page(self) -> PageLike: ...
    def cookies(self) -> list[dict[str, str]]: ...
    def close(self) -> None: ...


class BrowserLike(Protocol):
    def new_context(self, accept_downloads: bool) -> BrowserContextLike: ...
    def close(self) -> None: ...


class ChromiumLike(Protocol):
    def launch(self, headless: bool) -> BrowserLike: ...


class PlaywrightLike(Protocol):
    @property
    def chromium(self) -> ChromiumLike: ...


class PlaywrightContextLike(Protocol):
    def __enter__(self) -> PlaywrightLike: ...
    def __exit__(self, exc_type: object, exc: object, tb: object) -> None: ...


SyncPlaywrightFactory = Callable[[], PlaywrightContextLike]


def get_credential(env_var: str, service: str, username: str) -> str:
    """
    Retrieve credential from environment variable or keychain.
    
    Args:
        env_var: Environment variable name to check first
        service: Keychain service name
        username: Keychain username/account name
        
    Returns:
        Credential string
        
    Raises:
        ValueError: If credential not found in env var or keychain
    """
    # Try environment variable first
    value = os.environ.get(env_var)
    if value is not None and value.strip():
        return value
    
    # Try keychain
    try:
        keyring_value = keyring.get_password(service, username)
        if keyring_value is not None:
            return keyring_value
    except Exception as e:
        logger.debug(f"Keyring lookup failed for {service}/{username}: {e}")
    
    # Neither found
    raise ValueError(
        f"Credential not found: {env_var} (env var) or keyring service '{service}' / username '{username}'"
    )


def load_all_credentials() -> dict[str, str | list[str]]:
    """
    Load all required credentials from environment variables or keychain.
    
    Returns:
        Dictionary with all loaded credentials
        
    Raises:
        ValueError: If any required credential cannot be found
    """
    credentials: dict[str, str | list[str]] = {}
    
    try:
        # DSIJ credentials
        credentials['DSIJ_USERNAME'] = get_credential('DSIJ_USERNAME', 'dsij.in', 'username')
        credentials['DSIJ_PASSWORD'] = get_credential('DSIJ_PASSWORD', 'dsij.in', 'password')
        
        # SMTP host (needed for SMTP service name)
        credentials['SMTP_HOST'] = get_credential('SMTP_HOST', 'dsij.in', 'smtp_host')
        
        # SMTP credentials using SMTP_HOST as service name
        smtp_service = credentials['SMTP_HOST']
        credentials['SMTP_PORT'] = get_credential('SMTP_PORT', smtp_service, 'port')
        credentials['SMTP_USER'] = get_credential('SMTP_USER', smtp_service, 'user')
        credentials['SMTP_PASS'] = get_credential('SMTP_PASS', smtp_service, 'password')
        
        # Recipient emails (comma-separated, strip whitespace)
        recipient_var = os.environ.get('RECIPIENT_EMAILS')
        if recipient_var is None or not recipient_var.strip():
            # Try keyring fallback
            recipient_var = keyring.get_password('dsij.in', 'recipient_emails')
        if recipient_var is None or not recipient_var.strip():
            raise ValueError("Credential not found: RECIPIENT_EMAILS (env var) or keyring service 'dsij.in' / username 'recipient_emails'")
        credentials['RECIPIENT_EMAILS'] = [email.strip() for email in recipient_var.split(',')]
        
        # Cache path
        credentials['DSIJ_CACHE_PATH'] = get_credential('DSIJ_CACHE_PATH', 'dsij.in', 'cache_path')
        
        logger.info("All credentials loaded successfully")
        return credentials
        
    except ValueError as e:
        logger.error(f"Failed to load credentials: {e}")
        raise


def get_cache_dir() -> Path:
    """
    Get cache directory from environment variable or keychain.
    
    Creates directory if it doesn't exist.
    
    Returns:
        Path object pointing to cache directory
        
    Raises:
        ValueError: If DSIJ_CACHE_PATH is not set in env or keychain
    """
    cache_path = os.environ.get('DSIJ_CACHE_PATH')
    if not cache_path:
        cache_path = keyring.get_password('dsij.in', 'cache_path')
    if not cache_path:
        raise ValueError("DSIJ_CACHE_PATH not set in environment or keychain")
    
    cache_path = os.path.expanduser(cache_path)
    os.makedirs(cache_path, exist_ok=True)
    return Path(cache_path)


def sanitize_filename(name: str) -> str:
    """
    Sanitize filename by replacing special characters and limiting length.
    
    Args:
        name: Original filename
        
    Returns:
        Sanitized filename (max 200 chars, special chars replaced with underscores)
    """
    import re
    sanitized = re.sub(r'[^\w\-.]', '_', name)
    sanitized = re.sub(r'_+', '_', sanitized)
    return sanitized[:200]


def check_cache(cache_dir: Path, filename: str) -> bool:
    """
    Check if file exists in cache directory.
    
    Args:
        cache_dir: Path to cache directory
        filename: Filename to check
        
    Returns:
        True if file exists, False otherwise
    """
    filepath = cache_dir / filename
    return filepath.exists()


def sent_marker_path(cache_dir: Path, filename: str) -> Path:
    """Return the path for the sent-marker file for a given PDF filename."""
    return cache_dir / (filename + ".sent")


def was_sent(cache_dir: Path, filename: str) -> bool:
    """
    Check if an email was already sent for the given issue PDF.

    Args:
        cache_dir: Path to cache directory
        filename: PDF filename (e.g. 'dsij-2026-07-16.pdf')

    Returns:
        True if the sent marker exists, False otherwise
    """
    return sent_marker_path(cache_dir, filename).exists()


def mark_sent(cache_dir: Path, filename: str) -> None:
    """
    Record that an email was successfully sent for the given issue PDF.

    Args:
        cache_dir: Path to cache directory
        filename: PDF filename (e.g. 'dsij-2026-07-16.pdf')
    """
    marker = sent_marker_path(cache_dir, filename)
    marker.write_text(f"sent\n", encoding="utf-8")
    logger.info(f"Sent marker written: {marker}")


def validate_pdf(filepath: Path) -> bool:
    """
    Validate that a file is a valid PDF.
    
    Checks:
    - File exists
    - File size > 0
    - File starts with %PDF bytes
    
    Args:
        filepath: Path to file to validate
        
    Returns:
        True if valid PDF, False otherwise
    """
    if not filepath.exists():
        return False
    
    if filepath.stat().st_size == 0:
        return False
    
    try:
        with open(filepath, 'rb') as f:
            if f.read(4) != b'%PDF':
                return False
    except Exception:
        return False
    
    return True


def decrypt_pdf(encrypted_path: Path, decrypted_path: Path, password: str) -> bool:
    """
    Decrypt a PDF file using qpdf.
    
    Args:
        encrypted_path: Path to encrypted PDF
        decrypted_path: Path to write decrypted PDF
        password: Password for decryption (DSIJ uses username email)
        
    Returns:
        True on success, False on failure
    """
    try:
        result = subprocess.run(
            [
                "qpdf",
                "--decrypt",
                f"--password={password}",
                str(encrypted_path),
                str(decrypted_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        
        if result.returncode != 0:
            logger.error(f"qpdf decryption failed: {result.stderr}")
            return False
        
        if not validate_pdf(decrypted_path):
            logger.error(f"Decrypted file is not a valid PDF: {decrypted_path}")
            return False
        
        logger.info(f"Decrypted PDF to {decrypted_path}")
        return True
        
    except FileNotFoundError:
        logger.error("qpdf not found. Install with: brew install qpdf")
        return False
    except subprocess.TimeoutExpired:
        logger.error("qpdf decryption timed out")
        return False
    except Exception as e:
        logger.error(f"Failed to decrypt PDF: {e}")
        return False


def build_filename(metadata: dict[str, str]) -> str:
    """
    Build sanitized filename from metadata dictionary.
    
    Args:
        metadata: Dictionary with keys 'vol', 'issue', 'date'
                  e.g., {'vol': '41', 'issue': '11', 'date': '2024-01-15'}
        
    Returns:
        Sanitized filename like "dsij-2024-01-15.pdf"
    """
    date = metadata.get('date', 'unknown-date')
    filename = f"dsij-{date}.pdf"
    return sanitize_filename(filename)


def check_file_size(filepath: Path, max_mb: int = 25) -> bool:
    """
    Check if file size is under the specified limit.
    
    Args:
        filepath: Path to file to check
        max_mb: Maximum file size in megabytes (default: 25)
        
    Returns:
        True if file < max_mb, False otherwise
    """
    if not filepath.exists():
        logger.warning(f"File does not exist: {filepath}")
        return False
    
    file_size_mb = filepath.stat().st_size / (1024 * 1024)
    
    if file_size_mb >= max_mb:
        logger.warning(f"File size {file_size_mb:.2f}MB exceeds limit of {max_mb}MB: {filepath}")
        return False
    
    return True


def build_digest_pdf(input_path: Path, output_path: Path) -> bool:
    """
    Run the DSIJ parser to produce a digest PDF containing only the
    relevant sections (Choice Scrip, Low Priced Scrip, Technicals,
    Stock Recommendations, Kerbside, Special Supplement).

    Args:
        input_path: Path to decrypted full DSIJ PDF
        output_path: Path to write the digest PDF

    Returns:
        True on success (output_path was written), False on failure.
    """
    try:
        # Import lazily so the module is not required unless parsing is used
        from parser import build_digest  # noqa: PLC0415
        import fitz
    except ImportError as e:
        logger.error(f"Parser dependencies not available: {e}")
        return False

    try:
        summary = build_digest(input_path, output_path, verbose=False)
        pages_included = sum(len(v) for v in summary.values())
        logger.info(f"Digest built: {pages_included} pages across {len(summary)} sections → {output_path}")
        return output_path.exists() and output_path.stat().st_size > 0
    except Exception as e:
        logger.error(f"Failed to build digest PDF: {e}")
        return False


def compress_pdf(input_path: Path, output_path: Path, quality: str = "/ebook") -> bool:
    """
    Compress a PDF using ghostscript.

    Args:
        input_path: Path to input PDF
        output_path: Path to write compressed PDF
        quality: Ghostscript PDFSETTINGS preset (/screen, /ebook, /printer, /prepress)

    Returns:
        True on success, False on failure
    """
    try:
        result = subprocess.run(
            [
                "gs",
                "-sDEVICE=pdfwrite",
                "-dCompatibilityLevel=1.4",
                f"-dPDFSETTINGS={quality}",
                "-dNOPAUSE",
                "-dQUIET",
                "-dBATCH",
                f"-sOutputFile={output_path}",
                str(input_path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            logger.error(f"ghostscript compression failed: {result.stderr}")
            return False
        if not validate_pdf(output_path):
            logger.error(f"Compressed file is not a valid PDF: {output_path}")
            return False
        original_mb = input_path.stat().st_size / (1024 * 1024)
        compressed_mb = output_path.stat().st_size / (1024 * 1024)
        logger.info(f"Compressed PDF {original_mb:.1f}MB -> {compressed_mb:.1f}MB ({quality})")
        return True
    except FileNotFoundError:
        logger.error("ghostscript (gs) not found")
        return False
    except subprocess.TimeoutExpired:
        logger.error("ghostscript compression timed out")
        return False
    except Exception as e:
        logger.error(f"Failed to compress PDF: {e}")
        return False


def create_nxe_share(nxe_base_url: str, nxe_token: str, nxe_path: str,
                     is_directory: bool = False) -> str | None:
    """
    Create a public read-only share in NextExplorer and return the share URL.

    Args:
        nxe_base_url: Base URL of NextExplorer, e.g. 'https://browse.moonblade.work'
        nxe_token:    API bearer token
        nxe_path:     Path relative to NAS root, e.g. 'config/dsij/output/file.pdf'
        is_directory: True for a folder share, False for a file share

    Returns:
        Tuple of (shareUrl, directFileUrl), either may be None on failure.
        shareUrl      — browse page (good for folders)
        directFileUrl — direct download endpoint (good for files)
    """
    import urllib.request as _req
    import json as _json

    payload = _json.dumps({
        "sourcePath": nxe_path,
        "sourceSpace": "volume",
        "isDirectory": is_directory,
        "sharingType": "anyone",
        "accessMode": "readonly",
    }).encode()

    request = _req.Request(
        f"{nxe_base_url.rstrip('/')}/api/shares",
        data=payload,
        headers={
            "Authorization": f"Bearer {nxe_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with _req.urlopen(request, timeout=15) as resp:
            data = _json.loads(resp.read())
        # directFileUrl is returned as an internal URL; rewrite host to public one
        share_url  = data.get("shareUrl")          # https://browse.moonblade.work/share/TOKEN
        direct_url = data.get("directFileUrl")     # https://browse.moonblade.work/api/share/TOKEN
        # If the API was called via internal URL the host may differ — normalise to public
        public_host = "https://browse.moonblade.work"
        if direct_url and not direct_url.startswith(public_host):
            from urllib.parse import urlparse
            parsed = urlparse(direct_url)
            direct_url = public_host + parsed.path + ("?" + parsed.query if parsed.query else "")
        logger.info(f"NXE share created: {share_url} (direct: {direct_url}) for {nxe_path}")
        return share_url, direct_url
    except Exception as exc:
        logger.error(f"Failed to create NXE share for {nxe_path}: {exc}")
        return None, None


def _pdf_to_nxe_path(cache_dir: Path, pdf_path: Path) -> str:
    """
    Convert an absolute pod path like /cache/output/dsij-2026-12-14.pdf
    to a NextExplorer volume path like config/dsij/output/dsij-2026-12-14.pdf.

    The cache dir is mounted from NFS at /mnt/primary/root/config/dsij,
    so we strip the leading /cache prefix and prepend config/dsij.
    """
    try:
        rel = pdf_path.relative_to(cache_dir)
    except ValueError:
        rel = Path(pdf_path.name)
    return f"config/dsij/{rel}"


def _smtp_connect(smtp_config: dict[str, str]):
    """Open and return an authenticated SMTP connection."""
    port = int(smtp_config['port'])
    logger.info(f"Connecting to SMTP server {smtp_config['host']}:{port}")
    if port == 465:
        server = smtplib.SMTP_SSL(smtp_config['host'], port, timeout=300)
    else:
        server = smtplib.SMTP(smtp_config['host'], port, timeout=300)
        server.ehlo()
        logger.info("Starting TLS")
        server.starttls()
        server.ehlo()
    logger.info("Logging in")
    server.login(smtp_config['user'], smtp_config['password'])
    return server


def send_email_with_links(
    smtp_config: dict[str, str],
    recipients: list[str],
    metadata: dict[str, str],
    links: dict[str, str],          # label -> URL, e.g. {'Digest': '...', 'Full': '...', 'Folder': '...'}
) -> bool:
    """
    Send a text-only email with NextExplorer download links (no attachment).

    Args:
        smtp_config: SMTP connection config
        recipients:  List of recipient email addresses
        metadata:    Issue metadata for subject/body
        links:       Dict of label -> share URL to include in the email body

    Returns:
        True on success, False on failure.
    """
    vol   = metadata.get('vol', '')
    issue = metadata.get('issue', '')
    date  = metadata.get('date', '')

    subject = (
        f"DSIJ Magazine - Vol.{vol} Issue No.{issue} - {date}"
        if vol and issue and date else "DSIJ Magazine - Latest Issue"
    )

    link_lines = "\n".join(f"  {label}: {url}" for label, url in links.items())
    body = (
        f"DSIJ Magazine - Vol.{vol} Issue No.{issue} ({date})\n\n"
        f"Download links (NextExplorer):\n{link_lines}\n"
    )

    msg = MIMEMultipart()
    msg['From']    = smtp_config['user']
    msg['To']      = ', '.join(recipients)
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        server = _smtp_connect(smtp_config)
        try:
            server.send_message(msg)
            logger.info(f"Email with links sent successfully to {len(recipients)} recipient(s)")
            return True
        finally:
            try:
                server.quit()
            except Exception:
                pass
    except Exception as exc:
        logger.error(f"Failed to send email with links: {exc}")
        return False


def send_email(smtp_config: dict[str, str], recipients: list[str], metadata: dict[str, str], pdf_path: Path) -> bool:
    """
    Send email with PDF attachment via SMTP (fallback when NXE sharing unavailable).
    """
    try:
        # Check file size before sending; attempt ghostscript compression if too large
        if not check_file_size(pdf_path, max_mb=25):
            logger.warning(f"PDF too large ({pdf_path.stat().st_size / 1024 / 1024:.1f}MB), attempting ghostscript compression")
            compressed_path = pdf_path.with_suffix(".compressed.pdf")
            if compress_pdf(pdf_path, compressed_path):
                if check_file_size(compressed_path, max_mb=25):
                    logger.info(f"Using compressed PDF for email: {compressed_path}")
                    pdf_path = compressed_path
                else:
                    compressed_path.unlink(missing_ok=True)
                    logger.error(f"Compressed PDF still too large to send: {pdf_path}")
                    return False
            else:
                logger.error(f"PDF compression failed, cannot send: {pdf_path}")
                return False

        vol   = metadata.get('vol', '')
        issue = metadata.get('issue', '')
        date  = metadata.get('date', '')
        subject = (
            f"DSIJ Magazine - Vol.{vol} Issue No.{issue} - {date}"
            if vol and issue and date else "DSIJ Magazine - Latest Issue"
        )

        msg = MIMEMultipart()
        msg['From']    = smtp_config['user']
        msg['To']      = ', '.join(recipients)
        msg['Subject'] = subject
        msg.attach(MIMEText(
            f"DSIJ Magazine - Vol.{vol} Issue No.{issue} ({date})\n\nSee attached PDF.",
            'plain'
        ))

        with open(pdf_path, 'rb') as attachment:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment.read())
        encoders.encode_base64(part)
        part.add_header('Content-Disposition', f'attachment; filename= {pdf_path.name}')
        msg.attach(part)

        server = _smtp_connect(smtp_config)
        try:
            logger.info(f"Sending message ({pdf_path.stat().st_size / 1024 / 1024:.1f}MB attachment)")
            server.send_message(msg)
            logger.info(f"Email sent successfully to {len(recipients)} recipient(s)")
            return True
        finally:
            try:
                server.quit()
            except Exception:
                pass

    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        return False


def download_latest_issue(username: str, password: str, cache_dir: Path) -> tuple[Path, dict[str, str]]:
    """
    Download the latest issue of DSIJ magazine.

    Always navigates to the site to determine the current issue. Downloads the
    PDF only if it is not already cached locally. Email-send tracking is handled
    separately via sent-marker files (see was_sent / mark_sent).

    Args:
        username: DSIJ website username
        password: DSIJ website password
        cache_dir: Path to store downloaded PDFs

    Returns:
        Tuple of (filepath, metadata)
    """
    if os.environ.get("DSIJ_MOCK_LOGIN", "0") == "1":
        metadata = {'vol': '00', 'issue': '00', 'date': '2099-01-01'}
        filename = build_filename(metadata)
        filepath = cache_dir / filename
        if not check_cache(cache_dir, filename):
            _ = filepath.write_bytes(b"%PDF-1.4\n" + b"0" * 12000)
            if not validate_pdf(filepath):
                raise RuntimeError("Mock PDF generation failed validation")
            logger.info(f"MOCKED - wrote mock PDF to {filepath}")
        else:
            logger.info(f"MOCKED - cached PDF already exists at {filepath}")
        return filepath, metadata

    logger.info("Launching browser for DSIJ login and download")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        def save_debug_html(step: str) -> None:
            """Save current page HTML to cache_dir for debugging."""
            try:
                debug_path = cache_dir / f"debug_{step}.html"
                debug_path.write_text(page.content(), encoding="utf-8")
                logger.info(f"Debug HTML saved: {debug_path}")
            except Exception as e:
                logger.warning(f"Could not save debug HTML for step '{step}': {e}")

        try:
            logger.info("Navigating to DSIJ login page")
            page.goto("https://www.dsij.in/web/login", wait_until="networkidle", timeout=60000)
            save_debug_html("01_login_page")

            logger.info("Waiting for login field")
            page.wait_for_selector("input#login", state="visible", timeout=30000)
            
            logger.info("Filling username")
            page.fill("input#login", username)

            logger.info("Filling password")
            page.fill("input#password", password)

            logger.info("Dismissing any popup that may intercept submit click")
            try:
                page.evaluate("""
                    document.querySelectorAll('#Popup, .modal.show, [data-display="afterDelay"]').forEach(el => {
                        el.style.display = 'none';
                        el.classList.remove('show');
                    });
                    document.querySelectorAll('.modal-backdrop').forEach(el => el.remove());
                    document.body.classList.remove('modal-open');
                """)
                logger.info("Popup dismissed via JS")
            except Exception as e:
                logger.warning(f"Could not dismiss popup: {e}")

            logger.info("Clicking submit button")
            try:
                page.click("button[type='submit']")
            except Exception:
                logger.warning("Normal click failed, using JS submit as fallback")
                page.evaluate("document.querySelector('form').submit()")

            page.wait_for_load_state("networkidle", timeout=60000)
            save_debug_html("02_after_login")

            logger.info("Verifying login success")
            current_url = page.url
            logger.info(f"Current URL after login: {current_url}")
            
            if "/web/login" in current_url:
                raise RuntimeError("DSIJ login failed: still on login page after submit")

            logger.info(f"Login successful, now at: {current_url}")

            logger.info("Navigating to insights dashboard")
            try:
                response = page.goto(
                    "https://insights.dsij.in/subscription-dashboard",
                    wait_until="domcontentloaded",
                    timeout=60000,
                )
                logger.info(f"Insights dashboard response status: {response.status if response else 'None'}")
            except Exception as nav_error:
                logger.info(f"Navigation error (may be expected): {nav_error}")

            # insights.dsij.in uses client-side OIDC: navigating to subscription-dashboard
            # redirects to auth/signin#access_token=... which must be consumed by client-side JS.
            # Wait up to 15s for the handler to process the token and redirect to the dashboard.
            if "auth/signin" in page.url:
                logger.info("On OIDC callback URL - waiting for client-side token processing...")
                try:
                    page.wait_for_url(
                        lambda url: "auth/signin" not in url,
                        timeout=15000,
                    )
                    logger.info(f"Redirected to: {page.url}")
                except Exception:
                    logger.warning("Client-side OIDC redirect did not complete within 15s")

            logger.info(f"Current URL after insights nav: {page.url}")
            save_debug_html("03_insights_dashboard")

            # If still on auth/signin after waiting, the OIDC flow has failed
            if "auth/signin" in page.url:
                raise RuntimeError(
                    "Insights.dsij.in authentication failed - OIDC token not processed. "
                    "Check dsij.in SSO status and insights.dsij.in connectivity."
                )

            # Click the "Access" button for the DSIJ Magazine Online subscription
            # Selector updated: dashboard now uses aria-label instead of href with product ID
            access_selectors = [
                "[aria-label*='Access DSIJ Magazine']",
                "a[href*='dsij-magazine-online']",
                "a[href*='productid/22']",
            ]
            access_selector = ", ".join(access_selectors)
            page.wait_for_selector(access_selector, timeout=30000)
            
            logger.info("Clicking through to magazine subscription")
            page.click(access_selector)
            page.wait_for_load_state("domcontentloaded", timeout=60000)
            # Wait for redirect from client-side navigation
            if "subscription-dashboard" in page.url and "magazine" not in page.url:
                logger.info("Waiting for magazine page navigation...")
                try:
                    page.wait_for_url(lambda url: "magazine" in url or "issue" in url, timeout=15000)
                except Exception:
                    pass
            logger.info(f"Magazine page URL: {page.url}")

            # Allow selecting a specific issue by issue number (for backfilling missed issues)
            # e.g. DSIJ_ISSUE_NUMBER=1 selects the second-latest issue (0-indexed from top)
            issue_index = int(os.environ.get("DSIJ_ISSUE_INDEX", "0"))
            if issue_index > 0:
                logger.info(f"DSIJ_ISSUE_INDEX={issue_index} — selecting non-latest issue from listing")
            
            page.wait_for_selector("img[alt='Magazine Cover'], button:has-text('PDF'), button:has-text('Export'), img[alt='DSIJ Magazine Online']", timeout=30000)
            save_debug_html("04_magazine_page")

            logger.info("Extracting latest issue metadata and PDF key")
            # Wait for client-side rendered content (issue listings on the magazine page)
            try:
                page.wait_for_selector("strong:has-text('Issue Date'), strong:has-text('Issue No')", timeout=15000)
            except Exception:
                logger.warning("Issue metadata selectors not found after 15s; proceeding with available HTML")
            page_text = page.content()

            # Extract all vol/issue/date entries from the page (up to 5 issues listed)
            # Pattern: "Issue Date : DD Month YYYY" then "Vol. N Issue No. N"
            all_issues = re.findall(
                r"Issue Date\s*:?\s*</strong>\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4}).*?Issue No\s*:?\s*</strong>\s*Vol\.\s*(\d+)\s*Issue No\.\s*(\d+)",
                page_text,
                re.DOTALL,
            )
            logger.info(f"Found {len(all_issues)} issues on page: {all_issues}")

            class _IssueMatch:
                """Duck-typed match object compatible with .group(1) and .group(2) calls."""
                def __init__(self, vol, issue):
                    self._vol = vol
                    self._issue = issue
                def group(self, n):
                    return self._vol if n == 1 else self._issue

            issue_date_str = None
            if all_issues and issue_index < len(all_issues):
                selected = all_issues[issue_index]
                issue_date_str, vol_num_str, issue_num_str = selected
                vol_issue_match = _IssueMatch(vol_num_str.strip(), issue_num_str.strip())
                logger.info(f"Selected issue index {issue_index}: Vol.{vol_num_str} Issue {issue_num_str}, date={issue_date_str}")
            elif all_issues:
                logger.warning(f"DSIJ_ISSUE_INDEX={issue_index} out of range ({len(all_issues)} issues), using index 0")
                selected = all_issues[0]
                issue_date_str, vol_num_str, issue_num_str = selected
                vol_issue_match = _IssueMatch(vol_num_str.strip(), issue_num_str.strip())
            else:
                # Fallback: first vol/issue regex match in page
                vol_issue_match = re.search(r"Vol\.?\s*(\d+)\s*[,\s]*Issue\s*(?:No\.?\s*)?(\d+)", page_text, re.IGNORECASE)
                if not vol_issue_match:
                    vol_issue_match = re.search(r"Vol\.?(\d+)IssueNo\.?(\d+)", page_text, re.IGNORECASE)
                if not vol_issue_match:
                    vol_issue_match = re.search(r"Vol\.?(\d+)IssueNo\.?(\d+)\.jpg", page_text, re.IGNORECASE)
                if not vol_issue_match:
                    vol_issue_match = re.search(r"Volume\s*(\d+).*?Issue\s*(\d+)", page_text, re.IGNORECASE | re.DOTALL)
                if not vol_issue_match:
                    logger.error("Page content sample: " + page_text[:2000])
                    raise RuntimeError("Could not extract volume/issue from latest DSIJ issue page")

            pdf_key_match = re.search(r'productattachment/MagazineFNIIssues/[^"\']+\.pdf', page_text)
            if not pdf_key_match:
                pdf_key_match = re.search(r'DSIJ\d+\.pdf', page_text)

            # Convert issue date string (already extracted above from all_issues, or fall back)
            from datetime import datetime as _dt
            if issue_date_str:
                try:
                    date_str = _dt.strptime(issue_date_str.strip(), "%d %B %Y").strftime("%Y-%m-%d")
                except ValueError:
                    date_str = issue_date_str.strip()
            else:
                # Last resort: first YYYY-MM-DD in page (may be today's date, not issue date)
                fallback = re.search(r"(\d{4}-\d{2}-\d{2})", page_text)
                date_str = fallback.group(1) if fallback else "unknown-date"
                logger.warning(f"Could not extract issue date, using fallback: {date_str}")

            metadata = {
                'vol': vol_issue_match.group(1),
                'issue': vol_issue_match.group(2),
                'date': date_str,
            }

            filename = build_filename(metadata)
            filepath = cache_dir / filename

            # Also accept the PDF if it was already moved to the output subdir
            output_filepath = cache_dir / "output" / filename
            if output_filepath.exists():
                logger.info(f"Latest issue already in output dir: {output_filepath}; skipping download")
                return output_filepath, metadata

            if check_cache(cache_dir, filename):
                logger.info(f"Latest issue already cached at {filepath}; skipping download")
                return filepath, metadata

            cookies = context.cookies()
            cookie_str = "; ".join([f"{c.get('name', '')}={c.get('value', '')}" for c in cookies])
            
            vol_num = metadata['vol']
            issue_num = metadata['issue']
            pdf_key = f"productattachment/MagazineFNIIssues/RPNRCKSMHD_DSIJ{vol_num}{issue_num}.pdf"
            
            if pdf_key_match:
                pdf_key = pdf_key_match.group(0)
                logger.info(f"Found PDF key in page: {pdf_key}")
            else:
                logger.info(f"Using constructed PDF key: {pdf_key}")

            logger.info("Downloading PDF via API")
            import urllib.request
            import json as json_module
            
            api_url = "https://insights.dsij.in/api/download"
            payload = json_module.dumps({
                "api": "magazinefni",
                "parameters": f"key={pdf_key}"
            }).encode('utf-8')
            
            req = urllib.request.Request(
                api_url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Cookie": cookie_str,
                    "Origin": "https://insights.dsij.in",
                    "Referer": "https://insights.dsij.in/subscription-dashboard/my-subscription/dsij-magazine-online/productid/22",
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
                },
                method="POST"
            )
            
            os.makedirs(cache_dir, exist_ok=True)
            
            encrypted_path = cache_dir / f"encrypted_{filename}"
            with urllib.request.urlopen(req, timeout=120) as response:
                response_bytes = response.read()

            # API may return JSON with a fallbackUrl (pre-signed S3 URL) instead of raw PDF
            if response_bytes[:1] == b'{':
                try:
                    api_json = json_module.loads(response_bytes)
                    fallback_url = api_json.get("fallbackUrl") or api_json.get("url") or api_json.get("downloadUrl")
                    if fallback_url:
                        logger.info(f"API returned redirect URL, downloading from S3: {fallback_url[:80]}...")
                        s3_req = urllib.request.Request(fallback_url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(s3_req, timeout=120) as s3_response:
                            response_bytes = s3_response.read()
                    else:
                        logger.error(f"API returned unexpected JSON (no fallbackUrl): {response_bytes[:500]}")
                        raise RuntimeError("API returned JSON without a download URL")
                except json_module.JSONDecodeError:
                    pass  # not JSON, fall through to PDF validation

            with open(encrypted_path, 'wb') as f:
                f.write(response_bytes)

            if not validate_pdf(encrypted_path):
                raise RuntimeError(f"Downloaded file is not a valid PDF: {encrypted_path}")

            logger.info(f"Downloaded encrypted PDF to {encrypted_path}")
            
            if not decrypt_pdf(encrypted_path, filepath, username):
                raise RuntimeError(f"Failed to decrypt PDF with username as password")
            
            encrypted_path.unlink(missing_ok=True)
            logger.info(f"Decrypted and saved to {filepath}")

            return filepath, metadata

        finally:
            logger.info("Closing browser")
            context.close()
            browser.close()


if __name__ == "__main__":
    try:
        cache_dir = get_cache_dir()

        # PDFs are saved to <cache_dir>/output/ to keep the cache root tidy.
        output_dir = cache_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)

        # PDF_MODE controls which PDF(s) are shared/emailed.
        # reduced: digest only  |  full: full PDF only  |  both: both (default)
        pdf_mode = os.environ.get("DSIJ_PDF_MODE", "both").strip().lower()
        if pdf_mode not in ("reduced", "full", "both"):
            logger.warning(f"Unknown DSIJ_PDF_MODE={pdf_mode!r}; defaulting to 'both'")
            pdf_mode = "both"
        logger.info(f"PDF mode: {pdf_mode}")

        # FORCE_RESEND skips the sent-marker check and re-emails regardless.
        force_resend = os.environ.get("DSIJ_FORCE_RESEND", "0") == "1"
        if force_resend:
            logger.info("DSIJ_FORCE_RESEND=1 — sent-marker check will be skipped")

        # NextExplorer credentials for share-link emails
        nxe_token    = os.environ.get("NXE_TOKEN", "")
        nxe_base_url = os.environ.get("NXE_BASE_URL", "https://browse.moonblade.work")

        mock_login = os.environ.get("DSIJ_MOCK_LOGIN", "0") == "1"
        if mock_login:
            username = "mock-user"
            password = "mock-password"
        else:
            username = get_credential('DSIJ_USERNAME', 'dsij.in', 'username')
            password = get_credential('DSIJ_PASSWORD', 'dsij.in', 'password')

        logger.info(f"Using username: {username[:10]}...")
        # download_latest_issue saves the full PDF into cache_dir;
        # move it to output_dir afterwards.
        full_pdf_in_cache, metadata = download_latest_issue(username, password, cache_dir)
        full_filename = full_pdf_in_cache.name

        # Move the full PDF into output_dir (idempotent if already there)
        full_pdf = output_dir / full_filename
        if full_pdf_in_cache.resolve() == full_pdf.resolve():
            logger.info(f"Full PDF already in output dir: {full_pdf}")
        elif full_pdf.exists():
            logger.info(f"Full PDF already in output dir: {full_pdf}")
            full_pdf_in_cache.unlink(missing_ok=True)
        else:
            full_pdf_in_cache.rename(full_pdf)
            logger.info(f"Moved full PDF to output dir: {full_pdf}")

        logger.info(f"Latest issue ready: {full_pdf} (metadata={metadata})")

        if not force_resend and was_sent(cache_dir, full_filename):
            logger.info(f"Email already sent for {full_filename}; skipping (set DSIJ_FORCE_RESEND=1 to override)")
            sys.exit(0)

        try:
            smtp_host = get_credential('SMTP_HOST', 'dsij.in', 'smtp_host')
            smtp_port = get_credential('SMTP_PORT', smtp_host, 'port')
            smtp_user = get_credential('SMTP_USER', smtp_host, 'user')
            smtp_pass = get_credential('SMTP_PASS', smtp_host, 'password')
            recipient_var = os.environ.get('RECIPIENT_EMAILS') or keyring.get_password('dsij.in', 'recipient_emails')
            if not recipient_var:
                raise ValueError("No recipient emails configured")
            recipients = [email.strip() for email in recipient_var.split(',')]
        except ValueError as e:
            logger.warning(f"Email credentials not configured: {e} - skipping email send")
            sys.exit(0)

        smtp_config: dict[str, str] = {
            'host': smtp_host,
            'port': smtp_port,
            'user': smtp_user,
            'password': smtp_pass,
        }

        # --- Build digest if needed ---
        digest_pdf: Path | None = None
        if pdf_mode in ("reduced", "both"):
            digest_filename = full_filename.replace(".pdf", "-digest.pdf")
            digest_pdf = output_dir / digest_filename
            if digest_pdf.exists():
                logger.info(f"Reusing existing digest: {digest_pdf}")
            elif build_digest_pdf(full_pdf, digest_pdf):
                logger.info(f"Digest built: {digest_pdf}")
            else:
                logger.warning("Digest build failed; digest will not be shared")
                digest_pdf = None

        # --- Create NextExplorer share links ---
        links: dict[str, str] = {}
        if nxe_token:
            # Folder — browse link (shareUrl)
            folder_nxe_path = "config/dsij/output"
            folder_share, _ = create_nxe_share(nxe_base_url, nxe_token, folder_nxe_path, is_directory=True)
            if folder_share:
                links["Folder"] = folder_share

            # Files — direct download link (directFileUrl)
            if digest_pdf and pdf_mode in ("reduced", "both"):
                digest_nxe_path = _pdf_to_nxe_path(cache_dir, digest_pdf)
                _, direct = create_nxe_share(nxe_base_url, nxe_token, digest_nxe_path)
                if direct:
                    links["Digest (key sections)"] = direct

            if pdf_mode in ("full", "both"):
                full_nxe_path = _pdf_to_nxe_path(cache_dir, full_pdf)
                _, direct = create_nxe_share(nxe_base_url, nxe_token, full_nxe_path)
                if direct:
                    links["Full magazine"] = direct
        else:
            logger.warning("NXE_TOKEN not set — falling back to attachment email")

        # --- Send email ---
        if links:
            # Preferred path: text-only email with share links
            ok = send_email_with_links(smtp_config, recipients, metadata, links)
        else:
            # Fallback: attach whichever PDF(s) we have
            ok = True
            for pdf_path, label in (
                [(digest_pdf, "digest")] if pdf_mode == "reduced"
                else [(full_pdf, "full")] if pdf_mode == "full"
                else ([(digest_pdf or full_pdf, "digest"), (full_pdf, "full")])
            ):
                if pdf_path is None:
                    continue
                if not send_email(smtp_config, recipients, metadata, pdf_path):
                    logger.error(f"Failed to send {label} attachment email")
                    ok = False

        if ok:
            mark_sent(cache_dir, full_filename)
            sys.exit(0)
        else:
            sys.exit(1)

    except Exception as e:
        logger.error(f"Failed to fetch latest DSIJ issue: {e}")
        sys.exit(1)
