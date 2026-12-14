# make check: verify the evidence on plain Linux (or macOS, or Git Bash). Needs Python 3 and numpy; no QNX.
#   1. rerun the safety checker on all raw per-tick campaign logs and compare with the committed summary
#   2. tamper with seven real logs and require the checker to catch every one
#   3. recompute every result number in README.md and docs/RESULTS.md from results/ and compare with the pages
#   4. check that every code link in the README points at the function it names
# The on-target checks need a QNX target: tests/run-on-target.sh (output in results/tests_on_target.txt).
PYTHON ?= python3

.PHONY: check invariants doctored claims links
check: invariants doctored claims links
	@echo "make check: ALL PASSED"

invariants:
	$(PYTHON) tools/check_invariants.py results/fault_campaign_prereg --verify
	$(PYTHON) tools/check_invariants.py results/fault_campaign --verify
	$(PYTHON) tools/check_invariants.py results/kill_loop --verify
	for a in secure secure_nolock secure_hostile plain plain_nolock plain_hostile; do $(PYTHON) tools/check_invariants.py results/rogue/logs/$$a --verify || exit 1; done

doctored:
	$(PYTHON) tools/test_doctored.py results/fault_campaign

claims:
	$(PYTHON) tools/claims.py

links:
	$(PYTHON) tools/permalinks.py --check
