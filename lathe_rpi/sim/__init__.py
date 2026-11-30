"""
Machine simulator
=================
Runs the real HMI (MainWindow, wizards, motion controller, spindle monitor, modes)
on a simulated machine, drives every wizard like an operator would (buttons and
handwheels), records what the motors physically did and verifies the result.

    sim/recorder.py  simulated motors + spindle that record the true tool path
    sim/jobs.py      the jobs and the scripted operator
    sim/verify.py    independent checks of the tool path and of the trace log
    sim/runner.py    runs jobs live on screen or headless and writes the report

Entry point: ``python sim_run.py`` (see ``--help``).
"""
