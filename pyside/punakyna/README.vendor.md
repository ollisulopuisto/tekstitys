# Vendored Punakynä engine

Upstream: https://github.com/ollisulopuisto/punakyna
Exact revision: `UPSTREAM_COMMIT`. Licence: `LICENSE` (MIT).

The Python engine files are copied at this revision, with one local correction:
the number agreement of the negation (`NEG_NUMBER`) has
its pronouns and negations with their real letters (`minä`, `eivät`), so that it
finds them and never suggests `eivat`. Its regression tests
are in `pyside/tests/test_proofreading.py`.
Local regex hardening also makes digit/whitespace runs non-backtracking and
prevents repeated starts inside a digit run or across newline runs. Upstream's
pyproject.toml sets `package = false`, so this is an explicit source pin rather
than a non-installable git dependency. Update all files together from a reviewed
revision, preserve the licence, update UPSTREAM_COMMIT, then run the adapter tests
and signed Mac bundle smoke test. No corpus, private rule source collection,
parser downloads or neural weights are included.
