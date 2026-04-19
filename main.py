import os
import sys
import logging
import keyring
from pathlib import Path

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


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


def load_all_credentials() -> dict:
    """
    Load all required credentials from environment variables or keychain.
    
    Returns:
        Dictionary with all loaded credentials
        
    Raises:
        ValueError: If any required credential cannot be found
    """
    credentials = {}
    
    try:
        # DSIJ credentials
        credentials['DSIJ_USERNAME'] = get_credential('DSIJ_USERNAME', 'dsij.in', 'username')
        credentials['DSIJ_PASSWORD'] = get_credential('DSIJ_PASSWORD', 'dsij.in', 'password')
        
        # SMTP host (needed for SMTP service name)
        credentials['SMTP_HOST'] = get_credential('SMTP_HOST', 'SMTP_HOST', 'SMTP_HOST')
        
        # SMTP credentials using SMTP_HOST as service name
        smtp_service = credentials['SMTP_HOST']
        credentials['SMTP_PORT'] = get_credential('SMTP_PORT', smtp_service, 'port')
        credentials['SMTP_USER'] = get_credential('SMTP_USER', smtp_service, 'user')
        credentials['SMTP_PASS'] = get_credential('SMTP_PASS', smtp_service, 'password')
        
        # Recipient emails (comma-separated, strip whitespace)
        recipient_var = os.environ.get('RECIPIENT_EMAILS')
        if recipient_var is None or not recipient_var.strip():
            raise ValueError("Credential not found: RECIPIENT_EMAILS (env var) or keyring service 'RECIPIENT_EMAILS' / username 'emails'")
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
    Get cache directory from environment variable.
    
    Creates directory if it doesn't exist.
    
    Returns:
        Path object pointing to cache directory
        
    Raises:
        ValueError: If DSIJ_CACHE_PATH environment variable is not set
    """
    cache_path = os.environ.get('DSIJ_CACHE_PATH')
    if not cache_path:
        raise ValueError("DSIJ_CACHE_PATH environment variable is not set")
    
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


def build_filename(metadata: dict) -> str:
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


if __name__ == "__main__":
    try:
        creds = load_all_credentials()
        logger.info("Credential loading successful")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Credential loading failed: {e}")
        sys.exit(1)
