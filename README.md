# DSIJ Magazine Downloader

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Automatically download and email the latest [Dalal Street Investment Journal (DSIJ)](https://www.dsij.in/) magazine PDFs. Perfect for subscribers who want their bi-weekly issues delivered straight to their inbox.

## Features

- 🔐 **Secure credential storage** via macOS Keychain / system keyring
- 🌐 **Automated login** using Playwright browser automation
- 🔓 **PDF decryption** with qpdf (PDFs are encrypted with subscriber email)
- 📧 **Email delivery** via Gmail SMTP (or any SMTP provider)
- 💾 **Smart caching** to avoid re-downloading existing issues
- 📅 **Scheduler-friendly** - safe to run daily, only downloads new issues

## Prerequisites

- Python 3.9+
- [qpdf](https://github.com/qpdf/qpdf) for PDF decryption
- A valid DSIJ subscription

### Install qpdf

```bash
# macOS
brew install qpdf

# Ubuntu/Debian
sudo apt-get install qpdf

# Windows
choco install qpdf
```

## Quick Start

```bash
# Clone the repository
git clone https://github.com/moonblade/dsij-downloader.git
cd dsij-downloader

# Install dependencies
make install

# Configure DSIJ credentials
make setup

# (Optional) Configure email delivery
make setup-smtp

# Run
make run
```

## Configuration

### DSIJ Credentials (`make setup`)

| Setting | Description |
|---------|-------------|
| DSIJ Username | Your DSIJ login email |
| DSIJ Password | Your DSIJ login password |
| Cache Path | Directory to store downloaded PDFs (e.g., `~/.dsij`) |

### SMTP Settings (`make setup-smtp`)

| Setting | Description |
|---------|-------------|
| SMTP Host | e.g., `smtp.gmail.com` |
| SMTP Port | `587` (STARTTLS) or `465` (SSL) |
| SMTP User | Your email address |
| SMTP Password | App password (for Gmail, generate at [myaccount.google.com](https://myaccount.google.com/apppasswords)) |
| Recipient Emails | Comma-separated list of recipients |

### Environment Variables (Alternative)

You can also use environment variables instead of the keychain:

| Variable | Description |
|----------|-------------|
| `DSIJ_USERNAME` | DSIJ login email |
| `DSIJ_PASSWORD` | DSIJ login password |
| `DSIJ_CACHE_PATH` | PDF storage directory |
| `SMTP_HOST` | SMTP server hostname |
| `SMTP_PORT` | SMTP server port |
| `SMTP_USER` | SMTP username |
| `SMTP_PASS` | SMTP password |
| `RECIPIENT_EMAILS` | Comma-separated recipient list |

## Scheduling

The magazine is released bi-weekly. The script is idempotent - run it as often as you like; it only downloads new issues.

### Cron (Linux/macOS)

```bash
# Every Thursday at 9 AM
0 9 * * 4 cd /path/to/dsij-downloader && make run >> /var/log/dsij.log 2>&1
```

### launchd (macOS)

Create `~/Library/LaunchAgents/com.dsij.downloader.plist` and load with `launchctl load`.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| **Login fails** | Verify credentials with `make setup`. Check if DSIJ website is accessible. |
| **qpdf not found** | Install qpdf: `brew install qpdf` |
| **Email timeout** | Large PDFs (~12MB) may take 1-2 minutes to send. Timeout is set to 120s. |
| **Gmail auth error** | Use an [App Password](https://myaccount.google.com/apppasswords), not your regular password. |
| **Playwright error** | Run `make install` to reinstall Chromium. |

## How It Works

1. **Login**: Uses Playwright to authenticate with DSIJ website
2. **Navigate**: Browses to the magazine subscription dashboard
3. **Download**: Fetches the encrypted PDF via DSIJ's API
4. **Decrypt**: Uses qpdf with your email as the password
5. **Save**: Stores as `dsij-{date}.pdf` in your cache directory
6. **Email**: Sends to configured recipients via SMTP

## License

MIT License - see [LICENSE](LICENSE) for details.

## Disclaimer

This tool is for personal use by DSIJ subscribers. Please respect DSIJ's terms of service and do not redistribute downloaded content.
