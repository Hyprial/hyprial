"""Public projection of the selected receiving device and its named adapter route."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from mobe.core.domain.cells.model import Cell, CellError
from mobe.kernel import is_device_id_segment

_NAME = re.compile(r"[\w-][\w.-]{0,127}")


@dataclass(frozen=True, slots=True)
class ReceivingDevice:
    device: str
    epoch: int
    adapter: str
    route: str

    def __post_init__(self) -> None:
        if not isinstance(self.device, str) or not is_device_id_segment(self.device):
            raise CellError("invalid-cell", "invalid receiving device")
        if type(self.epoch) is not int or not 1 <= self.epoch <= 2**53 - 1:
            raise CellError("invalid-cell", "invalid receiving epoch")
        if any(
            not isinstance(name, str) or not _NAME.fullmatch(name)
            for name in (self.adapter, self.route)
        ):
            raise CellError(
                "invalid-cell", "delivery requires a named adapter and route"
            )

    def document(self) -> dict:
        return asdict(self)

    @classmethod
    def from_cell(cls, cell: Cell) -> ReceivingDevice | None:
        if "user.delivery" not in cell.params:
            return None
        value = cell.params["user.delivery"]
        if not isinstance(value, Mapping) or value.keys() != {
            "device",
            "epoch",
            "adapter",
            "route",
        }:
            raise CellError("invalid-cell", "invalid user.delivery fields")
        result = cls(**value)
        if not cell.has_member(result.device) or result.epoch > cell.revision:
            raise CellError(
                "invalid-cell", "selection does not match cell membership or revision"
            )
        return result
