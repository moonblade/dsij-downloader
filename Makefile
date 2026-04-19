.PHONY: setup install

setup:
	@command -v keyring >/dev/null 2>&1 || { echo "Error: keyring not found. Run 'pip install keyring' first."; exit 1; }
	@echo "Checking for keyring CLI..."
	@echo ""
	@read -p "Enter DSIJ username (email): " dsij_username; \
	echo "$$dsij_username" | keyring set dsij.in username; \
	echo "✓ Saved DSIJ username to keychain"
	@echo ""
	@read -sp "Enter DSIJ password: " dsij_password; \
	echo ""; \
	echo "$$dsij_password" | keyring set dsij.in password; \
	echo "✓ Saved DSIJ password to keychain"
	@echo ""
	@read -p "Enter SMTP host (e.g., smtp.gmail.com): " smtp_host && \
	echo "$$smtp_host" | keyring set SMTP_HOST SMTP_HOST && \
	echo "✓ Saved SMTP host to keychain" && \
	read -p "Enter SMTP port (usually 587): " smtp_port && \
	echo "$$smtp_port" | keyring set "$$smtp_host" port && \
	echo "✓ Saved SMTP port to keychain" && \
	read -p "Enter SMTP username: " smtp_user && \
	echo "$$smtp_user" | keyring set "$$smtp_host" user && \
	echo "✓ Saved SMTP username to keychain" && \
	read -sp "Enter SMTP password (app password for Gmail): " smtp_pass && \
	echo "" && \
	echo "$$smtp_pass" | keyring set "$$smtp_host" password && \
	echo "✓ Saved SMTP password to keychain"
	@echo ""
	@read -p "Enter recipient emails (comma-separated): " recipient_emails; \
	echo "$$recipient_emails" | keyring set dsij.in recipient_emails; \
	echo "✓ Saved recipient emails to keychain"
	@echo ""
	@read -p "Enter cache directory path (e.g., ~/dsij-cache): " cache_path; \
	echo "$$cache_path" | keyring set dsij.in cache_path; \
	echo "✓ Saved cache path to keychain"
	@echo ""
	@echo "Setup complete! Run 'make install' to install dependencies, then 'python main.py' to run."

install:
	pip install -r requirements.txt && playwright install chromium
