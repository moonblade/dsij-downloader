.PHONY: setup install run

setup:
	@python3 -c "import keyring" 2>/dev/null || { echo "Error: keyring not found. Run 'pip install keyring' first."; exit 1; }
	@echo "DSIJ Magazine Downloader - Credential Setup"
	@echo "==========================================="
	@echo ""
	@read -p "Enter DSIJ username (email): " dsij_username && \
	python3 -c "import keyring; keyring.set_password('dsij.in', 'username', '$$dsij_username')" && \
	echo "✓ Saved DSIJ username to keychain"
	@read -sp "Enter DSIJ password: " dsij_password && \
	echo "" && \
	python3 -c "import keyring; keyring.set_password('dsij.in', 'password', '$$dsij_password')" && \
	echo "✓ Saved DSIJ password to keychain"
	@echo ""
	@read -p "Enter SMTP host (e.g., smtp.gmail.com): " smtp_host && \
	python3 -c "import keyring; keyring.set_password('dsij.in', 'smtp_host', '$$smtp_host')" && \
	echo "✓ Saved SMTP host to keychain" && \
	read -p "Enter SMTP port (usually 587): " smtp_port && \
	python3 -c "import keyring; keyring.set_password('$$smtp_host', 'port', '$$smtp_port')" && \
	echo "✓ Saved SMTP port to keychain" && \
	read -p "Enter SMTP username: " smtp_user && \
	python3 -c "import keyring; keyring.set_password('$$smtp_host', 'user', '$$smtp_user')" && \
	echo "✓ Saved SMTP username to keychain" && \
	read -sp "Enter SMTP password (app password for Gmail): " smtp_pass && \
	echo "" && \
	python3 -c "import keyring; keyring.set_password('$$smtp_host', 'password', '$$smtp_pass')" && \
	echo "✓ Saved SMTP password to keychain"
	@echo ""
	@read -p "Enter recipient emails (comma-separated): " recipient_emails && \
	python3 -c "import keyring; keyring.set_password('dsij.in', 'recipient_emails', '$$recipient_emails')" && \
	echo "✓ Saved recipient emails to keychain"
	@read -p "Enter cache directory path (e.g., ~/dsij-cache): " cache_path && \
	python3 -c "import keyring; keyring.set_password('dsij.in', 'cache_path', '$$cache_path')" && \
	echo "✓ Saved cache path to keychain"
	@echo ""
	@echo "Setup complete! Run 'make install' to install dependencies, then 'python main.py' to run."

install:
	pip install -r requirements.txt && playwright install chromium

run:
	python3 main.py
