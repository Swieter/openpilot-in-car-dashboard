"""One file per car. pick() finds the right one from the name openpilot gives the car it is connected to.

To add a car, copy honda_odyssey_2018.py, change it, and add its class to CARS. docs/other-vehicles.md has the steps.
"""
from vehicles.generic import Generic
from vehicles.honda_odyssey_2018 import HondaOdyssey2018

CARS = [HondaOdyssey2018]
ALL = CARS + [Generic]
# every message any car file reads, for replay and for the tools
SERVICES = sorted({s for c in ALL for s in c.SERVICES})


def pick(fingerprint):
  """The car class for openpilot's carParams.carFingerprint. A car nobody has mapped gets Generic."""
  for c in CARS:
    if fingerprint in c.FINGERPRINTS:
      return c
  return Generic
