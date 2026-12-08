# Contributing

Bug reports and suggestions are welcome as GitHub issues. Please include the version (Help > About), what you did,
what you expected, and the `logs` folder of the results folder if there is an error.

## Principles the code keeps to

- **No number tuned to one network.** A limit comes from the station geometry and the velocity model, or it is a
  stated setting with its source.
- **Every number appears in the run card** with where it came from.
- **Nothing changes silently.** A default changes only with a note in the changelog; measured values are offered,
  never applied without the user choosing them.
- **A test with a known answer for every check**, usually on synthetic data from `workbench/synthetic.py`.
- **No real data in the repository.**

## Running the tests

    pip install -e ".[all,test]"
    pyflakes workbench tests
    pytest

The NonLinLoc test runs only when NonLinLoc is installed: put `NLLoc`, `Vel2Grid` and `Grid2Time` on the PATH, or set the environment variable `NONLINLOC_BIN` to the folder that holds them. Otherwise it is skipped.

On a computer without a screen, set `QT_QPA_PLATFORM=offscreen`.
