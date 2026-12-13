from dataclasses import dataclass
from datetime import date


@dataclass
class Order:
    order_id: str
    customer: str
    product: str
    quantity: int
    delivery_date: date
    status: str
    estimated_completion_date: date | None = None

    @property
    def normalized_status(self) -> str:
        """Return the status in a consistent format for comparisons."""
        return self.status.strip().casefold()

    @property
    def is_completed(self) -> bool:
        """Whether this order has been completed."""
        return self.normalized_status == "completed"
