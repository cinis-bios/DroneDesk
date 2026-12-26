"""The agent: a task in several steps that the local language model plans and DroneDesk carries out with its own tools.

- activity.py  every action, who asked for it, what was decided and what came of it (the Activity page)
- catalog.py   which tools the model is shown for one task, and which of them read text from outside
- brain.py     the model behind the agent (Ollama, one JSON object per step)
- loop.py      the run itself: the steps, the limits, the confirmations, the stop

The rules of what may run are not here: productivity/permissions.py decides, and the model has no say in it.
"""
