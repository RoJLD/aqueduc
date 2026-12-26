# Aqueduc: rules for working in this repo

- **Public**: no real name (the licence's notice aside), private repository, machine, home folder, key, setting or datum in the code,
  the tests, the docs or a commit message. Tests use invented data and never the network.
- A key is read from the environment, passed as `secret` to `web.get`, and never logged, stored or put in an error.
- A source enters with its terms in `docs/sources.md` and one right of use; unknown terms mean `personal`. No paid service, no way
  around a block or a CAPTCHA.
- `personal` data never enters the `open` feed. An unknown price is left out, never guessed.
- The feed's format is the hub kit's (feed format 1): a change of it starts there.
- Done: `ruff check .` and `pytest --cov=aqueduc --cov-fail-under=90` pass, README and docs follow. Merged by pull request.
