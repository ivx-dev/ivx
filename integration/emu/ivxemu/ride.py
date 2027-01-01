"""ivxemu.ride: how a car would ride a route, for a drive that has no times of its own (a planned route, a drawn GPX).
A velocity profile over distance by the forward-backward method: the speed each point allows (the cruise speed, and in a
corner what the side acceleration allows: sqrt(a_lat / curvature)); a forward pass that gathers speed no faster than the
car accelerates, a backward pass that brakes in time before a slower point; the lower of the two. Uphill takes away from
accelerating and helps braking, downhill the other way (g * grade). From the profile each point's time; drive.py plays it.
Python's own library only.
"""
import math

from . import drive as d

STEP_M = 5.0            # the route resampled so densely
SMOOTH_M = 15.0         # curvature over so much of the way on each side: a kink in the data is not a corner
G = 9.81


class Car:
    """What the ride allows: m/s^2 and km/h."""

    def __init__(self, kmh=50.0, accel=1.5, brake=2.5, side=2.0, crawl_kmh=8.0):
        self.kmh, self.accel, self.brake, self.side, self.crawl_kmh = kmh, accel, brake, side, crawl_kmh


def _local(points):
    """Metres east and north of the first point (the route is short against the earth)."""
    lat0, lon0 = points[0].lat, points[0].lon
    k = math.cos(math.radians(lat0))
    return [((p.lon - lon0) * 111320.0 * k, (p.lat - lat0) * 110540.0) for p in points]


def resample(points, step=STEP_M):
    """Points every STEP metres along the way, with their height where the route has one (else None)."""
    xy = _local(points)
    out, s_out = [points[0]], [0.0]
    s, carry = 0.0, 0.0
    for i in range(1, len(points)):
        (x0, y0), (x1, y1) = xy[i - 1], xy[i]
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg <= 0:
            continue
        a, b = points[i - 1], points[i]
        t = step - carry
        while t <= seg:
            k = t / seg
            ele = None if a.ele is None or b.ele is None else a.ele + k * (b.ele - a.ele)
            out.append(d.Point(a.lat + k * (b.lat - a.lat), a.lon + k * (b.lon - a.lon), ele))
            s_out.append(s + t)
            t += step
        carry = seg - (t - step)
        s += seg
    if s - s_out[-1] > 0.5:
        out.append(d.Point(points[-1].lat, points[-1].lon, points[-1].ele))
        s_out.append(s)
    return out, s_out


def curvature(points, s, reach=SMOOTH_M):
    """1/m at each point: the circle through the points REACH metres before and after it (Menger), 0 at the ends."""
    xy = _local(points)
    n = len(points)
    out = [0.0] * n
    j0 = j1 = 0
    for i in range(n):
        while j0 < i and s[i] - s[j0] > reach:
            j0 += 1
        j1 = max(j1, i)
        while j1 < n - 1 and s[j1] - s[i] < reach:
            j1 += 1
        if j0 == i or j1 == i:
            continue
        (ax, ay), (bx, by), (cx, cy) = xy[j0], xy[i], xy[j1]
        cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        ab, bc, ca = math.hypot(bx - ax, by - ay), math.hypot(cx - bx, cy - by), math.hypot(ax - cx, ay - cy)
        out[i] = 0.0 if ab * bc * ca == 0 else 2 * abs(cross) / (ab * bc * ca)
    return out


def profile(points, s, car):
    """m/s at each point: forward (accelerating) and backward (braking) passes over the speeds the points allow."""
    n = len(points)
    top = car.kmh / 3.6
    kappa = curvature(points, s)
    allow = [min(top, math.sqrt(car.side / k)) if k > 1e-6 else top for k in kappa]
    allow = [max(a, car.crawl_kmh / 3.6) for a in allow]       # a hairpin is driven slowly, not stood in
    grade = [0.0] * n
    for i in range(1, n):
        a, b = points[i - 1].ele, points[i].ele
        if a is not None and b is not None and s[i] > s[i - 1]:
            grade[i] = max(-0.3, min(0.3, (b - a) / (s[i] - s[i - 1])))
    v = [0.0] * n                                               # it sets off from standing
    for i in range(1, n):                                       # forward: no faster than it can gather speed
        acc = max(0.2, car.accel - G * grade[i])
        v[i] = min(allow[i], math.sqrt(v[i - 1] ** 2 + 2 * acc * (s[i] - s[i - 1])))
    v[-1] = 0.0                                                 # it stops at the end
    for i in range(n - 2, -1, -1):                              # backward: it brakes in time for what comes
        dec = max(0.5, car.brake + G * grade[i + 1])
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * dec * (s[i + 1] - s[i])))
    return v


def timed(points, car, begins=d.EPOCH):
    """The route's points with the times of the ride: each step at the mean of its two speeds (exact for an even
    acceleration). A step between two standstills (the start, the end) takes the time of a crawl."""
    pts, s = resample(points)
    v = profile(pts, s, car)
    crawl = car.crawl_kmh / 3.6
    t, out = 0.0, []
    for i, p in enumerate(pts):
        if i:
            mean = (v[i - 1] + v[i]) / 2
            t += (s[i] - s[i - 1]) / max(mean, crawl / 2)
        out.append(d.Point(p.lat, p.lon, p.ele, begins + t))
    return out, v, s


NEAR_M = 150.0          # the car this near the route is on it
ARRIVED_M = 100.0       # so little of the route left: it is there


def from_here(points, here):
    """The route as the car rides it from where it is now, with a word for how: ("on", metres from the nearest point)
    from the nearest point on; ("back", ...) the way back, when it is at the end already; ("far", metres to the first
    point) the route as it is, when the car is not on it; ("start", 0) with no place known.
    HERE is (lat, lon) or None: kept in memory only, never shown or logged."""
    if not here or here[0] is None or here[1] is None:
        return list(points), ("start", 0.0)
    pts, s = resample(points)
    xy = _local([d.Point(*here)] + pts)
    gap = [math.hypot(x - xy[0][0], y - xy[0][1]) for x, y in xy[1:]]
    k = min(range(len(pts)), key=gap.__getitem__)
    if gap[k] > NEAR_M:
        return list(points), ("far", gap[0])
    if s[-1] - s[k] >= ARRIVED_M:
        return pts[k:], ("on", gap[k])
    return pts[k::-1], ("back", gap[k])
