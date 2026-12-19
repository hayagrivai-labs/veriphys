"""Run the VeriPhys damped-oscillator assurance demonstration."""

from veriphys.runner import run_demo

if __name__ == "__main__":
    import json

    print(json.dumps(run_demo(), indent=2))
