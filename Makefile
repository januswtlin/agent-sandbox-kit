.PHONY: lint test

SHELL_SCRIPTS = install.sh libexec/agentctl bin/agentctl sandbox/sbx.sh sandbox/github-probe.sh github/apply-rulesets.sh

lint:
	@python3 -m compileall -q tools >/dev/null
	@python3 -m pyflakes tools
	@shellcheck $(SHELL_SCRIPTS)
	@actionlint
	@python3 -I tools/run.py docs-lint

test:
	@PYTHONPATH=tools python3 -m unittest discover -s tools/tests -q
