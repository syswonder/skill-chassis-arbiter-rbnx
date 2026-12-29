# Deployment config for the chassis command arbiter. All keys are fields of
# chassis_arbiter.arbiter.ArbiterConfig; invalid values fail Driver(CMD_INIT).

config:
  # string, ROS topic, default: /cmd_vel.
  # The single output topic this arbiter writes. It is the only writer of this
  # topic; every navigation source publishes to its own request topic instead.
  output_topic: /cmd_vel

  # map or list of {name, topic}; default: {} (auto-discovery).
  # Explicit command sources. When configured, only these topics are bound, and
  # each {name, topic} pair becomes the source name reported in status and
  # used in the first-come-first-served owner lease. Topic must be absolute.
  #
  # Mapping form (recommended for manifest):
  sources:
    nav2: /chassis/request/nav2
    vln: /chassis/request/vln
  #
  # List form is equivalent:
  # sources:
  #   - {name: nav2, topic: /chassis/request/nav2}
  #   - {name: vln,  topic: /chassis/request/vln}
  #
  # Empty/absent falls back to auto-discovery: any geometry_msgs/Twist topic
  # under request_prefix is watched, and the suffix is the source name.

  # string, topic prefix, default: /chassis/request/.
  # Used only when sources is empty. Topics under this prefix are discovered
  # from the ROS graph and their suffix becomes the source name.
  request_prefix: /chassis/request/

  # float, seconds, default: 0.5; must be > 0.
  # Owner lease: after this long without a non-zero command from the current
  # owner, ownership is released and output returns to zero. A new non-zero
  # command from any source can then acquire ownership.
  owner_timeout_s: 0.5

  # float, Hz, default: 50.0; must be > 0.
  # Rate at which output_topic is published.
  publish_hz: 50.0

  # float, default: 0.005.
  # |vx| and |wz| below this are treated as zero commands: they are forwarded
  # while owned but do not refresh the lease, and cannot acquire ownership.
  zero_epsilon: 0.005

  # float, seconds, default: 1.0.
  # How often the auto-discovery fallback rescans the ROS graph (unused when
  # sources is configured).
  discovery_interval_s: 1.0
