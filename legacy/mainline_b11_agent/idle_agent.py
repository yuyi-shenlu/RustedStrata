"""Idle SDK client: connects, writes ready, never submits anything.

Used as place-holder peer(s) so an external controller can drive the game
through the SDK HTTP API (practice / operation exploration session).
"""
import os
import runpy
import sys

os.environ["B11_IDLE"] = "1"
agent_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.py")
sys.argv[0] = agent_py
runpy.run_path(agent_py, run_name="__main__")
