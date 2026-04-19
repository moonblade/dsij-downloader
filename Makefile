.PHONY: setup setup-smtp install run

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

$(VENV):
	python3 -m venv $(VENV)

setup: $(VENV)
	@$(PIP) show keyring >/dev/null 2>&1 || { echo "Error: keyring not found. Run 'make install' first."; exit 1; }
	@echo "DSIJ Magazine Downloader - Credential Setup"
	@echo "==========================================="
	@echo "(Press Enter to keep existing value)"
	@echo ""
	@current=$$($(PYTHON) -c "import keyring; v=keyring.get_password('dsij.in', 'username'); print(v or '')"); \
	if [ -n "$$current" ]; then prompt="Enter DSIJ username [$$current]: "; else prompt="Enter DSIJ username (email): "; fi; \
	read -p "$$prompt" dsij_username; \
	if [ -z "$$dsij_username" ]; then dsij_username="$$current"; fi; \
	if [ -n "$$dsij_username" ]; then \
		$(PYTHON) -c "import keyring; keyring.set_password('dsij.in', 'username', '$$dsij_username')"; \
		echo "✓ Saved DSIJ username to keychain"; \
	else echo "⚠ Skipped (no value)"; fi
	@current=$$($(PYTHON) -c "import keyring; v=keyring.get_password('dsij.in', 'password'); print('***' if v else '')"); \
	if [ -n "$$current" ]; then prompt="Enter DSIJ password [existing]: "; else prompt="Enter DSIJ password: "; fi; \
	read -sp "$$prompt" dsij_password; echo ""; \
	if [ -z "$$dsij_password" ]; then \
		if [ -n "$$current" ]; then echo "✓ Keeping existing password"; else echo "⚠ Skipped (no value)"; fi; \
	else \
		$(PYTHON) -c "import keyring; keyring.set_password('dsij.in', 'password', '$$dsij_password')"; \
		echo "✓ Saved DSIJ password to keychain"; \
	fi
	@current=$$($(PYTHON) -c "import keyring; v=keyring.get_password('dsij.in', 'cache_path'); print(v or '')"); \
	if [ -n "$$current" ]; then prompt="Enter cache directory path [$$current]: "; else prompt="Enter cache directory path (e.g., ~/.dsij): "; fi; \
	read -p "$$prompt" cache_path; \
	if [ -z "$$cache_path" ]; then cache_path="$$current"; fi; \
	if [ -n "$$cache_path" ]; then \
		$(PYTHON) -c "import keyring; keyring.set_password('dsij.in', 'cache_path', '$$cache_path')"; \
		echo "✓ Saved cache path to keychain"; \
	else echo "⚠ Skipped (no value)"; fi
	@echo ""
	@echo "Setup complete! Run 'make install' to install dependencies, then 'make run' to run."
	@echo "To configure email sending, run 'make setup-smtp'"

setup-smtp: $(VENV)
	@$(PIP) show keyring >/dev/null 2>&1 || { echo "Error: keyring not found. Run 'make install' first."; exit 1; }
	@echo "DSIJ Magazine Downloader - SMTP Setup"
	@echo "======================================"
	@echo "(Press Enter to keep existing value)"
	@echo ""
	@current=$$($(PYTHON) -c "import keyring; v=keyring.get_password('dsij.in', 'smtp_host'); print(v or '')"); \
	if [ -n "$$current" ]; then prompt="Enter SMTP host [$$current]: "; else prompt="Enter SMTP host (e.g., smtp.gmail.com): "; fi; \
	read -p "$$prompt" smtp_host; \
	if [ -z "$$smtp_host" ]; then smtp_host="$$current"; fi; \
	if [ -n "$$smtp_host" ]; then \
		$(PYTHON) -c "import keyring; keyring.set_password('dsij.in', 'smtp_host', '$$smtp_host')"; \
		echo "✓ Saved SMTP host to keychain"; \
		current_port=$$($(PYTHON) -c "import keyring; v=keyring.get_password('$$smtp_host', 'port'); print(v or '')"); \
		if [ -n "$$current_port" ]; then prompt_port="Enter SMTP port [$$current_port]: "; else prompt_port="Enter SMTP port (usually 587): "; fi; \
		read -p "$$prompt_port" smtp_port; \
		if [ -z "$$smtp_port" ]; then smtp_port="$$current_port"; fi; \
		if [ -n "$$smtp_port" ]; then \
			$(PYTHON) -c "import keyring; keyring.set_password('$$smtp_host', 'port', '$$smtp_port')"; \
			echo "✓ Saved SMTP port to keychain"; \
		else echo "⚠ Skipped (no value)"; fi; \
		current_user=$$($(PYTHON) -c "import keyring; v=keyring.get_password('$$smtp_host', 'user'); print(v or '')"); \
		if [ -n "$$current_user" ]; then prompt_user="Enter SMTP username [$$current_user]: "; else prompt_user="Enter SMTP username: "; fi; \
		read -p "$$prompt_user" smtp_user; \
		if [ -z "$$smtp_user" ]; then smtp_user="$$current_user"; fi; \
		if [ -n "$$smtp_user" ]; then \
			$(PYTHON) -c "import keyring; keyring.set_password('$$smtp_host', 'user', '$$smtp_user')"; \
			echo "✓ Saved SMTP username to keychain"; \
		else echo "⚠ Skipped (no value)"; fi; \
		current_pass=$$($(PYTHON) -c "import keyring; v=keyring.get_password('$$smtp_host', 'password'); print('***' if v else '')"); \
		if [ -n "$$current_pass" ]; then prompt_pass="Enter SMTP password [existing]: "; else prompt_pass="Enter SMTP password (app password for Gmail): "; fi; \
		read -sp "$$prompt_pass" smtp_pass; echo ""; \
		if [ -z "$$smtp_pass" ]; then \
			if [ -n "$$current_pass" ]; then echo "✓ Keeping existing SMTP password"; else echo "⚠ Skipped (no value)"; fi; \
		else \
			$(PYTHON) -c "import keyring; keyring.set_password('$$smtp_host', 'password', '$$smtp_pass')"; \
			echo "✓ Saved SMTP password to keychain"; \
		fi; \
	else echo "⚠ Skipped SMTP setup (no host)"; fi
	@echo ""
	@current=$$($(PYTHON) -c "import keyring; v=keyring.get_password('dsij.in', 'recipient_emails'); print(v or '')"); \
	if [ -n "$$current" ]; then prompt="Enter recipient emails [$$current]: "; else prompt="Enter recipient emails (comma-separated): "; fi; \
	read -p "$$prompt" recipient_emails; \
	if [ -z "$$recipient_emails" ]; then recipient_emails="$$current"; fi; \
	if [ -n "$$recipient_emails" ]; then \
		$(PYTHON) -c "import keyring; keyring.set_password('dsij.in', 'recipient_emails', '$$recipient_emails')"; \
		echo "✓ Saved recipient emails to keychain"; \
	else echo "⚠ Skipped (no value)"; fi
	@echo ""
	@echo "SMTP setup complete!"

install: $(VENV)
	$(PIP) install -r requirements.txt && $(PYTHON) -m playwright install chromium

run:
	$(PYTHON) main.py
