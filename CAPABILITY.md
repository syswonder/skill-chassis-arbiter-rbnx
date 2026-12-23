---
description: Single-owner chassis velocity arbiter. Arbitrates manifest-configured command sources (nav2, vln, ...) onto one output topic by first-come-first-served ownership with a lease; reports owner and per-source drop counts.
---

# Chassis command arbiter

Provider ID: `chassis_arbiter`
Namespace: `robonix/service/chassis_arbiter`

This service is the **only writer** of the chassis velocity topic (default
`/cmd_vel`). Every navigation source publishes to its own request topic instead
of writing `/cmd_vel` directly, so two stacks (for example Nav2 and a VLN skill)
can coexist without overwriting each other's commands.

## Contracts

| Contract | IDL | Purpose |
| --- | --- | --- |
| `robonix/lifecycle/driver` | `lifecycle/srv/Driver.srv` | Shared Robonix lifecycle |
| `robonix/service/chassis_arbiter/status` | `chassis_arbiter_control/srv/ArbiterStatus.srv` | Read owner, lease age, latest command, drop counts and configured sources |

## Configure the command sources

`config.sources` maps each source name to the ROS topic it publishes on:

```yaml
service:
  - name: chassis_arbiter
    url: https://github.com/syswonder/skill-chassis-arbiter-rbnx
    config:
      output_topic: /cmd_vel
      sources:
        nav2: /chassis/request/nav2
        vln: /chassis/request/vln
      owner_timeout_s: 0.5
```

When `sources` is configured, only those topics are subscribed and only those
names appear in status; an unconfigured topic is ignored even if it sits under
`request_prefix`. When `sources` is omitted/empty, the arbiter falls back to
auto-discovery of every `geometry_msgs/Twist` topic under `request_prefix`
(default `/chassis/request/`), using the topic suffix as the source name.

## Arbitration semantics

1. A source acquires ownership by sending a **finite, non-zero** Twist while the
   arbiter is idle.
2. While owned, only that source's commands are forwarded. Commands from other
   sources are dropped (never queued); each drop increments that source's
   `dropped` counter.
3. The owner's zero commands are forwarded (so the owner can stop the base) but
   do **not** refresh the lease.
4. After `owner_timeout_s` without a non-zero command from the owner, the lease
   expires, output returns to zero and ownership is released; the next valid
   non-zero command from any source can then acquire.
5. Non-finite values (`NaN`/`inf`) are always dropped.

There is no explicit priority or preemption: the first source that sends a
non-zero command after the arbiter is idle wins the lease.

## Status

`robonix/service/chassis_arbiter/status` returns JSON:

```json
{
  "owner": "vln",
  "owner_nonzero_age_s": 0.04,
  "latest": {"vx": 0.12, "wz": 0.0},
  "dropped": {"nav2": 17},
  "accepted": {"vln": 42, "nav2": 31},
  "transitions": 3,
  "last_release": {"owner": "nav2", "age_s": 0.53},
  "config": {
    "output_topic": "/cmd_vel",
    "request_prefix": "/chassis/request/",
    "owner_timeout_s": 0.5,
    "publish_hz": 50.0,
    "zero_epsilon": 0.005,
    "sources": {"nav2": "/chassis/request/nav2", "vln": "/chassis/request/vln"}
  }
}
```

## Failure behaviour

| Condition | Result |
| --- | --- |
| Invalid config (bad `sources`, non-positive rate) | `Driver(CMD_INIT)` fails with the offending field |
| ROS loop does not become ready within 5 s | activation fails rather than pretending to arbitrate |
| Output publisher alive, no source owns lease | publishes zero Twist continuously |
| Owner stops sending non-zero for `owner_timeout_s` | output zero, ownership released |
| Shutdown / deactivate | ROS loop stops and final zero Twist is published |
