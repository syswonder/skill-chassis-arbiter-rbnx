"""Pure single-owner chassis command arbiter (no ROS imports).

Rules (first-come-first-served, decoupled from every skill):

* a source acquires ownership by sending a finite, non-zero Twist while the
  arbiter is IDLE;
* while OWNED(source), only that source's commands are forwarded; every other
  source's command is dropped (never queued);
* the owner's zero commands are forwarded (stop) but do not refresh the lease;
* after ``owner_timeout_s`` without a non-zero command from the owner the lease
  expires, ownership is released and output returns to zero; the next valid
  non-zero command from any source acquires.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
import time


def _parse_sources(raw) -> dict[str, str]:
    """Parse and validate the optional command-source list.

    Accepted shapes::

        sources:
          nav2: /chassis/request/nav2
          vln: /chassis/request/vln

        sources:
          - {name: nav2, topic: /chassis/request/nav2}
          - {name: vln,  topic: /chassis/request/vln}

    Empty/absent means prefix discovery via ``request_prefix`` as before.
    """
    if raw is None:
        return {}
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = []
        for entry in raw:
            if not isinstance(entry, dict) or "name" not in entry or "topic" not in entry:
                raise ValueError("sources entries must be {name, topic} mappings")
            items.append((entry["name"], entry["topic"]))
    else:
        raise ValueError("sources must be a mapping or a list of {name, topic}")

    out: dict[str, str] = {}
    seen_topics: set[str] = set()
    for name, topic in items:
        name = str(name).strip()
        topic = str(topic).strip()
        if not name or "/" in name:
            raise ValueError(f"invalid source name {name!r}")
        if not topic.startswith("/") or topic == "/":
            raise ValueError(f"source {name!r} topic must be absolute: {topic!r}")
        if name in out:
            raise ValueError(f"duplicate source name {name!r}")
        if topic in seen_topics:
            raise ValueError(f"duplicate source topic {topic!r}")
        seen_topics.add(topic)
        out[name] = topic
    return out


@dataclass(frozen=True)
class ArbiterConfig:
    output_topic: str = "/cmd_vel"
    request_prefix: str = "/chassis/request/"
    owner_timeout_s: float = 0.5
    publish_hz: float = 50.0
    zero_epsilon: float = 0.005
    discovery_interval_s: float = 1.0
    # Explicit name -> topic map. When empty, topics under request_prefix are
    # discovered automatically and the suffix is the source name.
    sources: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, cfg: dict | None) -> "ArbiterConfig":
        cfg = dict(cfg or {})
        base = cls()
        sources = _parse_sources(cfg.get("sources"))
        return cls(
            output_topic=str(cfg.get("output_topic", base.output_topic)),
            request_prefix=str(cfg.get("request_prefix", base.request_prefix)),
            owner_timeout_s=float(cfg.get("owner_timeout_s", base.owner_timeout_s)),
            publish_hz=float(cfg.get("publish_hz", base.publish_hz)),
            zero_epsilon=float(cfg.get("zero_epsilon", base.zero_epsilon)),
            discovery_interval_s=float(
                cfg.get("discovery_interval_s", base.discovery_interval_s)
            ),
            sources=sources,
        )


class ChassisArbiter:
    def __init__(self, config: ArbiterConfig | None = None, *, clock=time.monotonic):
        self.config = config or ArbiterConfig()
        self._clock = clock
        self._lock = threading.RLock()
        self._owner: str | None = None
        self._last_nonzero: float | None = None
        self._latest: tuple[float, float] = (0.0, 0.0)
        self._dropped: dict[str, int] = {}
        self._accepted: dict[str, int] = {}
        self._transitions = 0
        self._last_release: dict | None = None

    def source_for_topic(self, topic: str) -> str | None:
        if self.config.sources:
            for name, configured_topic in self.config.sources.items():
                if configured_topic == topic:
                    return name
            return None
        prefix = self.config.request_prefix
        if not topic.startswith(prefix):
            return None
        source = topic[len(prefix):].strip("/")
        return source or None

    def offer(self, source: str, vx: float, wz: float, now: float | None = None) -> bool:
        current = self._clock() if now is None else now
        if not (math.isfinite(vx) and math.isfinite(wz)):
            with self._lock:
                self._dropped[source] = self._dropped.get(source, 0) + 1
            return False
        active = abs(vx) > self.config.zero_epsilon or abs(wz) > self.config.zero_epsilon
        with self._lock:
            if self._owner is None:
                if not active:
                    return False
                self._owner = source
                self._last_nonzero = current
                self._latest = (float(vx), float(wz))
                self._transitions += 1
                self._accepted[source] = self._accepted.get(source, 0) + 1
                return True
            if source != self._owner:
                self._dropped[source] = self._dropped.get(source, 0) + 1
                return False
            self._latest = (float(vx), float(wz))
            self._accepted[source] = self._accepted.get(source, 0) + 1
            if active:
                self._last_nonzero = current
            return True

    def output(self, now: float | None = None) -> tuple[float, float, str | None]:
        current = self._clock() if now is None else now
        with self._lock:
            if (
                self._owner is not None
                and self._last_nonzero is not None
                and current - self._last_nonzero > self.config.owner_timeout_s
            ):
                self._last_release = {
                    "owner": self._owner,
                    "age_s": round(current - self._last_nonzero, 3),
                }
                self._owner = None
                self._last_nonzero = None
                self._latest = (0.0, 0.0)
            if self._owner is None:
                return 0.0, 0.0, None
            return self._latest[0], self._latest[1], self._owner

    def snapshot(self, now: float | None = None) -> dict:
        current = self._clock() if now is None else now
        with self._lock:
            age = (
                None
                if self._last_nonzero is None
                else round(max(0.0, current - self._last_nonzero), 3)
            )
            return {
                "owner": self._owner,
                "owner_nonzero_age_s": age,
                "latest": {"vx": round(self._latest[0], 4), "wz": round(self._latest[1], 4)},
                "dropped": dict(self._dropped),
                "accepted": dict(self._accepted),
                "transitions": self._transitions,
                "last_release": self._last_release,
                "config": {
                    "output_topic": self.config.output_topic,
                    "request_prefix": self.config.request_prefix,
                    "owner_timeout_s": self.config.owner_timeout_s,
                    "publish_hz": self.config.publish_hz,
                    "zero_epsilon": self.config.zero_epsilon,
                    "sources": dict(self.config.sources),
                },
            }
