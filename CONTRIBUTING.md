# Contributing to ZebraFET

Bug reports, questions, suggestions, and code are all welcome, whether or not you
write software. Everything goes through
[GitHub Issues](https://github.com/MoschenHTS/ZebraFET/issues), which needs a free
GitHub account.

---

## Reporting a bug

Open a [new issue](https://github.com/MoschenHTS/ZebraFET/issues/new) and include:

- the ZebraFET version (shown under **Help → About ZebraFET**, or in the **ZebraFET**
  menu on macOS) and your operating system;
- the steps that lead to the problem;
- what you expected, and what happened instead;
- a screenshot or the error message, if there is one.

A project archive (`.zfet`) helps to reproduce problems with scoring or analysis.
Issues are public, so **do not attach unpublished or confidential data**. A small
made-up project that shows the same problem is enough.

If a number looks wrong, say which value you expected and how you obtained it
(by hand, or with which other software).

---

## Getting help

Check the User Guide first, inside the app under **Help → User Guide**. If it does
not answer your question, open an issue.

---

## Suggesting a feature

Open an issue describing what you are trying to do in the lab and where ZebraFET
gets in the way. If the request relates to OECD TG 236, cite the paragraph.

---

## Contributing code

Please open an issue before starting on a larger change, so that we can agree on
the approach.

### Setup

Requires **Python 3.10+**.

```bash
git clone https://github.com/MoschenHTS/ZebraFET.git
cd ZebraFET
pip install -r requirements.txt -e ".[dev]"
python main.py
```

External contributors should fork the repository first and clone the fork.

### Tests

```bash
pytest
```

The tests run without a display. On Linux, Qt also needs a few system libraries,
listed in the [build workflow](.github/workflows/build-installers.yml).

### Pull requests

1. Create a branch from `main`.
2. Keep each pull request to one change.
3. Add or update tests for any change in behaviour.
4. Run the test suite.
5. Describe what changed and why, and link the issue (`Closes #12`).

Changes to the statistics (`src/core/biostatistics.py`) need a reference for the
method and a test against a value obtained independently of ZebraFET.

---

## License

ZebraFET is released under the [GNU General Public License v3.0](LICENSE).
Contributions are accepted under the same license.
