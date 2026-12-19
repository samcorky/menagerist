"""How a worked-out value is written in a response."""

from datetime import date
from decimal import Decimal

import pytest

from app.modules.graph.adapters.api.node.schemas import ComputedValueResponse
from app.modules.graph.application.get_computed_values import ComputedValue
from app.modules.graph.domain.expression import ValueType
from app.modules.graph.domain.expression_functions import Money
from app.shared_kernel.dates import DateParts

pytestmark = pytest.mark.fast


@pytest.mark.parametrize(
    ("kind", "value", "written", "currency"),
    [
        (ValueType.NUMBER, Decimal(36), 36, None),
        (ValueType.NUMBER, Decimal("2.5"), 2.5, None),
        (ValueType.TEXT, "ab", "ab", None),
        (ValueType.BOOLEAN, True, True, None),
        (ValueType.DATE, date(2026, 1, 2), "2026-01-02", None),
        (ValueType.PARTIAL_DATE, DateParts(2026, 1, None), "2026-01", None),
        (ValueType.MONEY, Money(amount=Decimal("3.5"), currency="GBP"), 3.5, "GBP"),
        (ValueType.NUMBER, None, None, None),
    ],
)
def test_each_kind_of_value_is_written_plainly(
    kind: ValueType, value: object, written: object, currency: str | None
) -> None:
    """Numbers, dates and amounts come out as JSON a client can read."""
    response = ComputedValueResponse.from_domain(
        ComputedValue(key="k", type=kind, value=value)  # type: ignore[arg-type]
    )

    assert (response.value, response.currency) == (written, currency)
    assert response.type == kind.value
