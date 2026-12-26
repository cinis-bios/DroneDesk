"""The welcome setup (DroneDesk V3): who the user is, what this PC can run, and only the models they need.

pc.py        what the PC is
catalog.py   every installable part: what it is for, its size, its memory, where it comes from, how to tell it is there
planner.py   answers + PC -> the parts to install and the settings that go with them (pure: no Qt, no network)
installer.py downloads (resumable, with progress), Ollama pulls and Python environments, one part after another
"""
