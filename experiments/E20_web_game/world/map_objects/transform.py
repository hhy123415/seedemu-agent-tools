from dataclasses import dataclass, field


Vector3 = tuple[float, float, float]
# Center of an object's base in the coordinate frame specified by its field.
BaseCenter = Vector3


@dataclass(frozen=True)
class Rotation:
    """UE rotation angles in degrees."""

    pitch: float = 0
    yaw: float = 0
    roll: float = 0


@dataclass(frozen=True)
class Transform:
    """Scale, then rotate about the base center, then place in world space."""

    base_center: BaseCenter
    rotation: Rotation = field(default_factory=Rotation)
    scale: Vector3 = (1.0, 1.0, 1.0)

