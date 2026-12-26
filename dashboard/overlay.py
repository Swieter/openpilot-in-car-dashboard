"""What openpilot sees on the road, for drawing over the camera picture. Listens only, like the rest.

openpilot's driving model publishes where it plans to drive, the lane lines and the road edges as points in metres
(x forward, y right, z down, from the camera). This keeps the latest set plus the camera's aim (calibration), and
hands the page a small matrix that turns such a point into a place on the picture. The page does the drawing.
The same maths as openpilot's own screen (selfdrive/ui/mici/onroad/augmented_road_view.py and model_renderer.py).
"""
import math

# event names differ between openpilot 1.0 (first) and the older schema the replay reads logs with (second)
MODEL = ("modelV2",)
CALIB = ("extrinsicsCalibration", "liveCalibration")
CAMSTATE = ("narrowRoadCameraState", "roadCameraState")
CAM_SERVICES = ["modelV2", "extrinsicsCalibration", "narrowRoadCameraState"]   # what to subscribe to on the comma
CAM_EVENTS = set(MODEL + CALIB + CAMSTATE)

# narrow road camera: width, height, focal length in pixels (openpilot common/transformations/camera.py)
CAMERAS = {"os04c10": (1344, 760, 1141.5), "ar0231": (1928, 1208, 2648.0), "ox03c10": (1928, 1208, 2648.0)}
DEFAULT_SENSOR = "os04c10"
HEIGHT = 1.22          # metres, camera above the road, until calibration says otherwise
KEEP = 2               # send every 2nd model point: 17 of 33 is plenty for a line


def rot_from_euler(roll, pitch, yaw):
  cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
  return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
          [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
          [-sp, cp * sr, cp * cr]]


def matmul(a, b):
  return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


VIEW_FROM_DEVICE = [[0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0]]   # device x fwd, y right, z down -> picture x right, y down, z into it


def xyz(line):
  x, y, z = list(line.x)[::KEEP], list(line.y)[::KEEP], list(line.z)[::KEEP]
  return [[round(a, 2), round(b, 2), round(c, 2)] for a, b, c in zip(x, y, z)]


class Overlay:
  def __init__(self):
    self.rpy = None
    self.height = HEIGHT
    self.sensor = None
    self.model = None
    self.n = 0

  def ingest(self, w, ev):
    if w in MODEL:
      m = ev.modelV2
      probs = list(m.laneLineProbs)
      self.model = {
        "path": xyz(m.position),
        "lanes": [{"p": xyz(ln), "prob": round(probs[i], 2) if i < len(probs) else 0.0} for i, ln in enumerate(m.laneLines)],
        "edges": [xyz(e) for e in m.roadEdges],
      }
      self.n += 1
    elif w in CALIB:
      c = getattr(ev, w)
      rpy = list(c.rpyCalib)
      if len(rpy) == 3 and str(c.calStatus) == "calibrated":
        self.rpy = rpy
      try:
        h = list(c.height)
        if h and 0.5 < h[0] < 3:
          self.height = h[0]
      except Exception:  # noqa: BLE001  (older schema has no height)
        pass
    elif w in CAMSTATE:
      s = str(getattr(ev, w).sensor)
      if s in CAMERAS:
        self.sensor = s

  def matrix(self):
    """Picture place from a point in metres: u = (M p)[0] / (M p)[2], v = (M p)[1] / (M p)[2], both 0..1."""
    wd, ht, f = CAMERAS[self.sensor or DEFAULT_SENSOR]
    k = [[f / wd, 0.0, 0.5], [0.0, f / ht, 0.5], [0.0, 0.0, 1.0]]
    r = rot_from_euler(*self.rpy) if self.rpy else [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    return [[round(x, 6) for x in row] for row in matmul(k, matmul(VIEW_FROM_DEVICE, r))]

  def report(self):
    wd, ht, _ = CAMERAS[self.sensor or DEFAULT_SENSOR]
    return {"m": self.matrix(), "calibrated": self.rpy is not None, "sensor": self.sensor, "aspect": round(wd / ht, 4),
            "height": round(self.height, 2), "n": self.n, "model": self.model}
