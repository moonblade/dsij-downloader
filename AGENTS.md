# DSIJ Downloader - Agent Guide

## Project Overview

DSIJ Downloader automates downloading bi-weekly magazine PDFs from Dalal Street Investment Journal (dsij.in) and emailing them to subscribers.

## Architecture

```
main.py          # Single-file application
├── Credentials  # Loaded from keyring or environment variables
├── Browser      # Playwright for login & navigation
├── Download     # urllib for PDF API calls
├── Decrypt      # qpdf subprocess for PDF decryption
└── Email        # smtplib for SMTP delivery
```

## Key Flows

### Login Flow
1. Navigate to `https://www.dsij.in/web/login`
2. Fill `input#login` (email) and `input#password`
3. Click `button[type='submit']`
4. Verify redirect away from `/web/login`

### Download Flow
1. Navigate to `https://insights.dsij.in/subscription-dashboard`
2. Click magazine link (`a[href*='productid/22']`)
3. Extract vol/issue from page content via regex
4. POST to `https://insights.dsij.in/api/download` with session cookies
5. Decrypt PDF using `qpdf --decrypt --password={email}`

### Credential Storage
- Primary: macOS Keychain via `keyring` library
- Fallback: Environment variables
- Services: `dsij.in` (DSIJ creds), `smtp.gmail.com` (SMTP creds)

## File Naming

Output: `dsij-{date}.pdf` (e.g., `dsij-2024-01-15.pdf`)

Cache location: Configured via `dsij.in/cache_path` in keyring

## Dependencies

- `playwright` - Browser automation
- `keyring` - Secure credential storage  
- `requests` - HTTP client (unused, kept for potential future use)
- `beautifulsoup4` - HTML parsing (unused, kept for potential future use)
- `qpdf` - External binary for PDF decryption

## Make Targets

| Target | Description |
|--------|-------------|
| `make install` | Install Python deps + Playwright Chromium |
| `make setup` | Configure DSIJ credentials interactively |
| `make setup-smtp` | Configure SMTP/email settings interactively |
| `make run` | Execute the downloader |

## Error Handling

- Login failure: Check for `/web/login` in URL after submit
- PDF validation: Verify `%PDF` magic bytes
- Decryption failure: qpdf returns non-zero exit code
- Email timeout: 120s timeout for large attachments

## Testing

Set `DSIJ_MOCK_LOGIN=1` to skip browser and generate a mock PDF for testing email flow.
