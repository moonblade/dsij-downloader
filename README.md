# DSIJ Magazine Downloader

A Python script to automatically download the latest bi-weekly Dalal Street Investment Journal (DSIJ) magazine and email it to multiple recipients.

## Prerequisites

- Python 3.9+
- Playwright (Chromium)

## Installation

1. Install dependencies:
   ```bash
   pip install playwright keyring
   ```
2. Install Chromium browser for Playwright:
   ```bash
   playwright install chromium
   ```

## Environment Variables

The script uses environment variables for configuration. You can also use the system keychain (see below) for most values.

| Variable | Description | Keychain Service | Keychain User |
|----------|-------------|------------------|---------------|
| `DSIJ_USERNAME` | DSIJ website login email | `dsij.in` | `username` |
| `DSIJ_PASSWORD` | DSIJ website login password | `dsij.in` | `password` |
| `SMTP_HOST` | SMTP server host (e.g., smtp.gmail.com) | `SMTP_HOST` | `SMTP_HOST` |
| `SMTP_PORT` | SMTP server port (usually 587 for STARTTLS) | `[SMTP_HOST]` | `port` |
| `SMTP_USER` | SMTP username | `[SMTP_HOST]` | `user` |
| `SMTP_PASS` | SMTP password | `[SMTP_HOST]` | `password` |
| `RECIPIENT_EMAILS` | Comma-separated list of recipient emails | N/A | N/A |
| `DSIJ_CACHE_PATH` | Path to store downloaded PDFs | `dsij.in` | `cache_path` |

## Keychain Setup

For better security, you can store credentials in your system's keychain using the `keyring` CLI:

### DSIJ Credentials
```bash
keyring set dsij.in username your_email@example.com
keyring set dsij.in password your_secret_password
keyring set dsij.in cache_path /path/to/save/pdfs
```

### SMTP Credentials
```bash
keyring set SMTP_HOST SMTP_HOST smtp.gmail.com
keyring set smtp.gmail.com port 587
keyring set smtp.gmail.com user your_smtp_user
keyring set smtp.gmail.com password your_smtp_password
```

## Usage

Run the script manually:
```bash
python main.py
```

### Scheduling

The magazine is released bi-weekly on Thursdays. The script handles caching, so you can safely run it weekly or even daily. It will only download and email if a new issue is found (or if the cache is empty).

#### Cron Example (Weekly on Thursday)
```cron
0 9 * * 4 cd /path/to/project && /path/to/venv/bin/python main.py
```

## Troubleshooting

- **Credentials Not Found**: Ensure environment variables are set or keychain entries are correctly created. The script checks `env` first, then `keyring`.
- **SMTP Errors**: Verify your SMTP host, port, and credentials. Gmail users may need an "App Password". Ensure STARTTLS is supported.
- **Playwright Errors**: Run `playwright install chromium` to ensure the browser is installed. If running in a headless environment, ensure all system dependencies are met.
- **File Too Large**: The script has a 25MB limit for email attachments to prevent failures with most email providers.
