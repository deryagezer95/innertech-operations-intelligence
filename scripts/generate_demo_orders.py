import csv
from datetime import date, timedelta
from pathlib import Path


FIELDNAMES = (
    "order_id",
    "customer",
    "product",
    "quantity",
    "delivery_date",
    "status",
    "estimated_completion_date",
)

# delivery offset and estimated completion offset are relative to the
# reference date, so the sample stays useful whenever it is regenerated.
DEMO_ORDERS = (
    ("DEMO-001", "Gamma Dış Ticaret", "Ürün Z", 250, -12, "Completed", -13),
    ("DEMO-002", "ABC Plastik", "Ürün X", 1000, -9, "In Progress", -7),
    ("DEMO-003", "Beta Makine", "Ürün Y", 500, -4, "In Progress", -3),
    ("DEMO-004", "Nova Packaging", "Kraft Packaging Film", 5000, 5, "In Progress", 8),
    ("DEMO-005", "Atlas Manufacturing", "Steel Parts", 1200, 6, "In Progress", 6),
    ("DEMO-006", "Nova Trade", "Electronic Components", 300, 2, "In Progress", 1),
    ("DEMO-007", "Orion Logistics", "Packaging Material", 5000, 14, "In Progress", 10),
    ("DEMO-008", "Delta Industrial", "Machine Parts", 80, 4, "New", None),
    ("DEMO-009", "Zenith Industries", "Industrial Valve", 750, 1, "In Progress", 1),
    ("DEMO-010", "Meridian Components", "Precision Fittings", 420, 3, "New", 2),
)


def generate_demo_orders(
    output_path: str | Path | None = None,
    today: date | None = None,
) -> Path:
    """Generate balanced demonstration orders using dates relative to today."""
    reference_date = date.today() if today is None else today
    path = (
        Path(output_path)
        if output_path is not None
        else Path(__file__).resolve().parents[1] / "data" / "orders.csv"
    )
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open(mode="w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDNAMES)
        writer.writeheader()

        for (
            order_id,
            customer,
            product,
            quantity,
            delivery_offset,
            status,
            estimated_offset,
        ) in DEMO_ORDERS:
            delivery_date = reference_date + timedelta(days=delivery_offset)
            estimated_date = (
                reference_date + timedelta(days=estimated_offset)
                if estimated_offset is not None
                else None
            )

            writer.writerow(
                {
                    "order_id": order_id,
                    "customer": customer,
                    "product": product,
                    "quantity": quantity,
                    "delivery_date": delivery_date.isoformat(),
                    "status": status,
                    "estimated_completion_date": (
                        estimated_date.isoformat()
                        if estimated_date is not None
                        else ""
                    ),
                }
            )

    return path


if __name__ == "__main__":
    generated_path = generate_demo_orders()
    print(f"Demo orders generated: {generated_path}")
    print(f"Total demo orders: {len(DEMO_ORDERS)}")
