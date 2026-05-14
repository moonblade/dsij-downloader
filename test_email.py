#!/usr/bin/env python3
import sys
import os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from main import send_email, get_credential
import keyring

# Get SMTP credentials
smtp_host = get_credential('SMTP_HOST', 'dsij.in', 'smtp_host')
smtp_port = get_credential('SMTP_PORT', smtp_host, 'port')
smtp_user = get_credential('SMTP_USER', smtp_host, 'user')
smtp_pass = get_credential('SMTP_PASS', smtp_host, 'password')

recipient_var = os.environ.get('RECIPIENT_EMAILS') or keyring.get_password('dsij.in', 'recipient_emails')
recipients = [email.strip() for email in recipient_var.split(',')]

smtp_config = {
    'host': smtp_host,
    'port': smtp_port,
    'user': smtp_user,
    'password': smtp_pass,
}

metadata = {
    'vol': '41',
    'issue': '12',
    'date': '2026-04-30',
}

pdf_path = Path.home() / 'Documents' / 'dsij' / 'dsij-2026-04-30.pdf'

print(f"Sending email to: {recipients}")
print(f"PDF: {pdf_path} ({pdf_path.stat().st_size / 1024 / 1024:.1f}MB)")

if send_email(smtp_config, recipients, metadata, pdf_path):
    print("✅ Email sent successfully!")
    sys.exit(0)
else:
    print("❌ Email send failed")
    sys.exit(1)
