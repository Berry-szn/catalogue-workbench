# Release checklist: the steps left for you

Everything up to here is done: the code, the tests, the package, the Windows build, the licence and the documents.
These steps need your accounts and your decisions.

## Before the first push

1. **Fill in `CITATION.cff`**: your affiliation, ORCID and any co-authors (for example your supervisor), and remove
   the `#` in front of those lines.
2. **Data permissions**: the repository holds synthetic data only (`.gitignore` refuses MiniSEED and DIMAS files).
   Ask before adding any Bolshe-Bannye or Mutnovsky sample, and record the permission in the README.
3. **Read `README.md` once** and change anything you want worded differently.

## On GitHub

4. Create an empty repository, for example `catalogue-workbench` (no README, no licence: both are here already).
5. In this folder (it is already a git repository with one commit):

       git remote add origin https://github.com/YOUR-NAME/catalogue-workbench.git
       git push -u origin main

6. Open the **Actions** tab: the `tests` workflow runs on Linux and Windows. Wait for it to pass.
7. Put the GitHub address into `CITATION.cff` (`repository-code`) and `pyproject.toml` (`[project.urls]`), commit
   and push.

## The release

8. **Zenodo**: sign in at zenodo.org with GitHub and switch the repository on (Account > GitHub) *before* the
   release, so the release gets a DOI.
9. Tag and push:

       git tag v1.0.10
       git push origin v1.0.10

   The `windows-exe` workflow builds `CatalogueWorkbench-VERSION-windows.zip`, with the version in its name.
10. On GitHub, **Releases > Draft a new release** from the tag. Paste the 1.0.10 part of `CHANGELOG.md`, and
    attach the Windows zip, the user manual, the quick guide and the method document (PDFs).
11. Put the DOI from Zenodo into `CITATION.cff` and the README, commit and push.

## Later

12. For a later version: change `__version__` in `workbench/__init__.py`, add a section for it at the top of
    `CHANGELOG.md`, then tag it (for example `v1.0.10`) and release as above.
13. Optional: publish to PyPI so `pip install catalogue-workbench` works (an account at pypi.org, then
    `python -m build` and `twine upload dist/*`).

The event score and false-event rate (B3) are kept out of this repository until the paper is published.
