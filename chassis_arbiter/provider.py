"""Robonix service provider for the generic chassis command arbiter."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sys
import threading
import time

from robonix_api import Err, Ok, Service

logging.basicConfig(
    level=logging.INFO,
    format="[chassis_arbiter] %(message)s",
)
log = logging.getLogger("chassis_arbiter")


def _add_codegen_paths() -> None:
    root = Path(__file__).resolve().parent.parent
    for path in (
        root / "rbnx-build" / "codegen" / "proto_gen",
        root / "rbnx-build" / "codegen" / "robonix_mcp_types",
    ):
        if path.is_dir():
            sys.path.insert(0, str(path))


_add_codegen_paths()

from chassis_arbiter_control_mcp import (  # noqa: E402
    ArbiterStatus_Request,
    ArbiterStatus_Response,
)
from chassis_arbiter.arbiter import ArbiterConfig, ChassisArbiter  # noqa: E402

STATUS_CONTRACT = "robonix/service/chassis_arbiter/status"
provider = Service(id="chassis_arbiter", namespace="robonix/service/chassis_arbiter")

_arbiter = ChassisArbiter()
_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop: threading.Event | None = None
_ready: threading.Event | None = None
_errors: list[str] = []


def _offer_and_log(source: str, vx: float, wz: float) -> None:
    before = _arbiter.snapshot()["owner"]
    accepted = _arbiter.offer(source, vx, wz)
    after = _arbiter.snapshot()["owner"]
    if accepted and before != after and after is not None:
        log.info("chassis owner -> %s (vx=%.3f wz=%.3f)", after, vx, wz)
    elif not accepted and after is not None and source != after:
        # Log drops sparsely to avoid flooding at 50 Hz.
        pass


def _ros_loop(stop_event: threading.Event, ready_event: threading.Event, errors: list[str]) -> None:
    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.node import Node

    cfg = _arbiter.config
    node = None
    pub = None
    rclpy.init()
    try:
        node = rclpy.create_node("chassis_arbiter")
        pub = node.create_publisher(Twist, cfg.output_topic, 10)
        subs: dict[str, object] = {}

        def discover() -> None:
            for name, types in node.get_topic_names_and_types():
                if name in subs or "geometry_msgs/msg/Twist" not in types:
                    continue
                source = _arbiter.source_for_topic(name)
                if source is None:
                    continue
                def cb(msg: Twist, _source: str = source) -> None:
                    _offer_and_log(_source, float(msg.linear.x), float(msg.angular.z))
                subs[name] = node.create_subscription(Twist, name, cb, 50)
                node.get_logger().info(f"watching request topic {name} (source={source})")

        if cfg.sources:
            # Manifest configured the command sources: bind exactly these
            # topics, whether or not a publisher is currently advertising.
            for source, topic in cfg.sources.items():
                def configured_cb(msg: Twist, _source: str = source) -> None:
                    _offer_and_log(_source, float(msg.linear.x), float(msg.angular.z))
                subs[topic] = node.create_subscription(Twist, topic, configured_cb, 50)
                node.get_logger().info(
                    f"watching configured request topic {topic} (source={source})"
                )
        else:
            discover()
            node.create_timer(cfg.discovery_interval_s, discover)

        def tick() -> None:
            vx, wz, _owner = _arbiter.output()
            msg = Twist()
            msg.linear.x = float(vx)
            msg.angular.z = float(wz)
            pub.publish(msg)

        node.create_timer(1.0 / max(cfg.publish_hz, 1.0), tick)
        ready_event.set()
        while not stop_event.is_set():
            rclpy.spin_once(node, timeout_sec=0.05)
    except Exception as error:  # noqa: BLE001
        errors.append(f"{type(error).__name__}: {error}")
        log.exception("arbiter ROS loop failed")
    finally:
        try:
            if pub is not None:
                zero = Twist()
                pub.publish(zero)
            if node is not None:
                node.destroy_node()
        finally:
            rclpy.try_shutdown()


def _start() -> tuple[bool, str]:
    global _thread, _stop, _ready, _errors
    with _lock:
        if _thread is not None:
            return True, ""
        _stop = threading.Event()
        _ready = threading.Event()
        _errors = []
        _thread = threading.Thread(
            target=_ros_loop,
            args=(_stop, _ready, _errors),
            name="chassis-arbiter-ros",
            daemon=True,
        )
        thread = _thread
    try:
        thread.start()
    except RuntimeError as error:
        with _lock:
            _thread = None
        return False, str(error)
    if not _ready.wait(5.0):
        _stop.set()
        thread.join(2.0)
        with _lock:
            _thread = None
        return False, "ROS loop did not become ready within 5 seconds"
    if _errors:
        return False, _errors[-1]
    return True, ""


def _stop_loop() -> None:
    global _thread, _stop, _ready
    with _lock:
        thread = _thread
        stop = _stop
        _thread = None
        _stop = None
        _ready = None
    if stop is not None:
        stop.set()
    if thread is not None:
        thread.join(4.0)


@provider.on_init
def on_init(cfg: dict):
    global _arbiter
    try:
        _arbiter = ChassisArbiter(ArbiterConfig.from_mapping(cfg))
    except Exception as error:  # noqa: BLE001
        return Err(f"invalid arbiter config: {error}")
    log.info(
        "config: prefix=%s output=%s timeout=%.2fs hz=%.1f eps=%.3f sources=%s",
        _arbiter.config.request_prefix,
        _arbiter.config.output_topic,
        _arbiter.config.owner_timeout_s,
        _arbiter.config.publish_hz,
        _arbiter.config.zero_epsilon,
        _arbiter.config.sources or "auto-discovery",
    )
    ok, detail = _start()
    return Ok() if ok else Err(f"arbiter ROS loop failed: {detail}")


@provider.on_activate
def on_activate():
    ok, detail = _start()
    return Ok() if ok else Err(detail)


@provider.on_deactivate
def on_deactivate():
    _stop_loop()
    return Ok()


@provider.on_shutdown
def on_shutdown():
    _stop_loop()
    return Ok()


@provider.mcp(STATUS_CONTRACT)
def status(req: ArbiterStatus_Request) -> ArbiterStatus_Response:
    return ArbiterStatus_Response(json=json.dumps(_arbiter.snapshot(), ensure_ascii=False))


if __name__ == "__main__":
    provider.run()
