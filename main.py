import os
import sys
import logging
import re
import importlib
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
    def content(self) -> str: ...
    def expect_download(self, timeout: int) -> DownloadWaiterLike: ...


class BrowserContextLike(Protocol):
    def new_page(self) -> PageLike: ...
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


def build_filename(metadata: dict[str, str]) -> str:
    """
    Build sanitized filename from metadata dictionary.
    
    Args:
        metadata: Dictionary with keys 'vol', 'issue', 'date'
                  e.g., {'vol': '41', 'issue': '11', 'date': '2024-01-15'}
        
    Returns:
        Sanitized filename like "DSIJ_Vol41_Issue11_2024-01-15.pdf"
    """
    vol = metadata.get('vol', '')
    issue = metadata.get('issue', '')
    date = metadata.get('date', '')
    
    filename = f"DSIJ_Vol{vol}_Issue{issue}_{date}.pdf"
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


def send_email(smtp_config: dict[str, str], recipients: list[str], metadata: dict[str, str], pdf_path: Path) -> bool:
    """
    Send email with PDF attachment via SMTP.
    
    Args:
        smtp_config: Dictionary with keys 'host', 'port', 'user', 'password'
        recipients: List of email addresses to send to
        metadata: Dictionary with keys 'vol', 'issue', 'date' for subject line
        pdf_path: Path to PDF file to attach
        
    Returns:
        True on success, False on failure
    """
    try:
        # Check file size before sending
        if not check_file_size(pdf_path, max_mb=25):
            logger.error(f"PDF file too large to send: {pdf_path}")
            return False
        
        # Build email subject
        vol = metadata.get('vol', '')
        issue = metadata.get('issue', '')
        date = metadata.get('date', '')
        
        if vol and issue and date:
            subject = f"DSIJ Magazine - Vol.{vol} Issue No.{issue} - {date}"
        else:
            subject = "DSIJ Magazine - Latest Issue"
        
        # Create message
        msg = MIMEMultipart()
        msg['From'] = smtp_config['user']
        msg['To'] = ', '.join(recipients)
        msg['Subject'] = subject
        
        # Add plain text body
        body = f"""
Latest DSIJ Magazine Issue

Volume: {vol}
Issue: {issue}
Date: {date}

Please see attached PDF.
"""
        msg.attach(MIMEText(body, 'plain'))
        
        # Attach PDF
        with open(pdf_path, 'rb') as attachment:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment.read())
        
        encoders.encode_base64(part)
        part.add_header('Content-Disposition', f'attachment; filename= {pdf_path.name}')
        msg.attach(part)
        
        # Connect and send
        logger.info(f"Connecting to SMTP server {smtp_config['host']}:{smtp_config['port']}")
        with smtplib.SMTP(smtp_config['host'], int(smtp_config['port']), timeout=30) as server:
            server.starttls()
            server.login(smtp_config['user'], smtp_config['password'])
            server.send_message(msg)
        
        logger.info(f"Email sent successfully to {len(recipients)} recipient(s)")
        return True
        
    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        return False


def download_latest_issue(username: str, password: str, cache_dir: Path) -> tuple[Path, dict[str, str]]:
    """
    Download the latest issue of DSIJ magazine.
    
    Checks cache first. If not found, uses Playwright to login and download.
    
    Args:
        username: DSIJ website username
        password: DSIJ website password
        cache_dir: Path to store downloaded PDFs
        
    Returns:
        Tuple of (filepath, metadata)
    """
    cached_candidates = sorted(cache_dir.glob("DSIJ_Vol*_Issue*_*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
    if cached_candidates:
        cached_file = cached_candidates[0]
        match = re.match(r"DSIJ_Vol(?P<vol>[^_]+)_Issue(?P<issue>[^_]+)_(?P<date>.+)\.pdf$", cached_file.name)
        metadata = {
            'vol': match.group('vol') if match else 'unknown',
            'issue': match.group('issue') if match else 'unknown',
            'date': match.group('date') if match else 'unknown-date',
        }
        logger.info(f"Latest issue already cached at {cached_file}; skipping download and browser launch")
        return cached_file, metadata

    if os.environ.get("DSIJ_MOCK_LOGIN", "0") == "1":
        metadata = {'vol': '00', 'issue': '00', 'date': '2099-01-01'}
        filename = build_filename(metadata)
        filepath = cache_dir / filename
        if not check_cache(cache_dir, filename):
            _ = filepath.write_bytes(b"%PDF-1.4\n" + b"0" * 12000)
            if not validate_pdf(filepath):
                raise RuntimeError("Mock PDF generation failed validation")
            logger.info(f"MOCKED - no credentials available. Wrote mock PDF to {filepath}")
        else:
            logger.info(f"MOCKED - cached PDF already exists at {filepath}")
        return filepath, metadata

    logger.info("Launching browser for DSIJ login and download")

    sync_playwright = cast(
        SyncPlaywrightFactory,
        importlib.import_module("playwright.sync_api").sync_playwright,
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        try:
            logger.info("Navigating to DSIJ login page")
            page.goto("https://www.dsij.in/web/login", wait_until="domcontentloaded", timeout=60000)

            logger.info("Filling login credentials")
            login_field = page.locator("input[name='login']")
            if login_field.count() == 0:
                login_field = page.locator("input[type='email'], input[name='username']").first
            if login_field.count() == 0:
                raise RuntimeError("Login field not found on DSIJ login page")
            login_field.fill(username)

            password_field = page.locator("input[name='password'], input[type='password']").first
            if password_field.count() == 0:
                raise RuntimeError("Password field not found on DSIJ login page")
            password_field.fill(password)

            logger.info("Submitting login form")
            if page.locator("button[type='submit']").count() > 0:
                page.locator("button[type='submit']").first.click()
            elif page.locator("button:has-text('Log in')").count() > 0:
                page.locator("button:has-text('Log in')").first.click()
            elif page.locator("button:has-text('Login')").count() > 0:
                page.locator("button:has-text('Login')").first.click()
            else:
                raise RuntimeError("Login submit button not found on DSIJ login page")

            page.wait_for_load_state("networkidle", timeout=60000)

            logger.info("Verifying login success")
            login_failed = page.locator(".alert-danger, .oe_login_form .text-danger, .o_login_alert").count() > 0
            still_on_login_page = "/web/login" in page.url
            if login_failed or still_on_login_page:
                raise RuntimeError("DSIJ login failed: authentication was not successful")

            logger.info("Navigating to insights dashboard")
            page.goto(
                "https://insights.dsij.in/subscription-dashboard",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            page.wait_for_timeout(2000)
            
            logger.info("Clicking through to magazine subscription")
            magazine_link = page.locator("a[href*='dsij-magazine-online'], a[href*='productid/22']").first
            if magazine_link.count() > 0:
                magazine_link.click()
                page.wait_for_load_state("domcontentloaded", timeout=60000)
            else:
                page.goto(
                    "https://insights.dsij.in/subscription-dashboard/my-subscription/dsij-magazine-online/productid/22",
                    wait_until="domcontentloaded",
                    timeout=60000,
                )
            
            page.wait_for_selector("img[alt='Magazine Cover'], button:has-text('PDF'), button:has-text('Export')", timeout=30000)

            logger.info("Extracting latest issue metadata and PDF key")
            page_text = page.content()
            
            pdf_key_match = re.search(r'productattachment/MagazineFNIIssues/[^"\']+\.pdf', page_text)
            if not pdf_key_match:
                pdf_key_match = re.search(r'DSIJ\d+\.pdf', page_text)
            
            vol_issue_match = re.search(r"Vol\.?\s*(\d+)\s*[,\s]*Issue\s*(?:No\.?\s*)?(\d+)", page_text, re.IGNORECASE)
            if not vol_issue_match:
                vol_issue_match = re.search(r"Vol\.?(\d+)IssueNo\.?(\d+)", page_text, re.IGNORECASE)
            if not vol_issue_match:
                vol_issue_match = re.search(r"Volume\s*(\d+).*?Issue\s*(\d+)", page_text, re.IGNORECASE | re.DOTALL)
            if not vol_issue_match:
                logger.error("Page content sample: " + page_text[:2000])
                raise RuntimeError("Could not extract volume/issue from latest DSIJ issue page")

            date_match = re.search(r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", page_text)
            if not date_match:
                date_match = re.search(r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})", page_text)

            metadata = {
                'vol': vol_issue_match.group(1),
                'issue': vol_issue_match.group(2),
                'date': date_match.group(1).replace('/', '-') if date_match else 'unknown-date',
            }

            filename = build_filename(metadata)
            filepath = cache_dir / filename

            if check_cache(cache_dir, filename):
                logger.info(f"Latest issue already cached at {filepath}; skipping download")
                return filepath, metadata

            cookies = context.cookies()
            cookie_str = "; ".join([f"{c['name']}={c['value']}" for c in cookies])
            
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
            with urllib.request.urlopen(req, timeout=120) as response:
                with open(filepath, 'wb') as f:
                    f.write(response.read())

            if not validate_pdf(filepath):
                raise RuntimeError(f"Downloaded file is not a valid PDF: {filepath}")

            logger.info(f"Downloaded latest issue to {filepath}")
            return filepath, metadata

        finally:
            logger.info("Closing browser")
            context.close()
            browser.close()


if __name__ == "__main__":
    try:
        # Load all credentials
        try:
            credentials = load_all_credentials()
        except ValueError as e:
            logger.warning(f"Credentials load warning: {e}")
            credentials = {}
        
        # Get cache directory
        cache_dir = get_cache_dir()
        
        # Download latest issue
        mock_login = os.environ.get("DSIJ_MOCK_LOGIN", "0") == "1"
        if mock_login:
            username = "mock-user"
            password = "mock-password"
        else:
            username_val = credentials.get('DSIJ_USERNAME', '')
            password_val = credentials.get('DSIJ_PASSWORD', '')
            username = username_val if isinstance(username_val, str) else ''
            password = password_val if isinstance(password_val, str) else ''
        
        filepath, metadata = download_latest_issue(username, password, cache_dir)
        logger.info(f"Latest issue ready: {filepath} (metadata={metadata})")
        
        # Check if we should send email
        recipients_val = credentials.get('RECIPIENT_EMAILS', [])
        recipients = recipients_val if isinstance(recipients_val, list) else []
        if not recipients or len(recipients) == 0:
            logger.warning("No recipient emails configured - skipping email send")
            sys.exit(0)
        
        # Send email
        smtp_config: dict[str, str] = {
            'host': str(credentials.get('SMTP_HOST', '')),
            'port': str(credentials.get('SMTP_PORT', '')),
            'user': str(credentials.get('SMTP_USER', '')),
            'password': str(credentials.get('SMTP_PASS', '')),
        }
        
        if send_email(smtp_config, recipients, metadata, filepath):
            logger.info("Email sent successfully")
            sys.exit(0)
        else:
            logger.error("Failed to send email")
            sys.exit(1)
            
    except Exception as e:
        logger.error(f"Failed to fetch latest DSIJ issue: {e}")
        sys.exit(1)
