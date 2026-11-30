from __future__ import annotations

from pydantic import BaseModel


class CustomerProfile(BaseModel):
    """One customer's feature record as stored by the ETL pipeline."""

    customer_id: str
    segment: str
    region: str
    customer_notes: str = ""
    licensed_seats: int
    active_seat_ratio_30d: float
    champion_count: int
    tenure_months: int
    monthly_revenue: float
    logins_30d: int
    usage_change_pct: float
    support_tickets_90d: int
    nps: int
    days_to_renewal: int
    payment_failures_90d: int
    onboarding_complete: bool
    support_ticket_rate: float
    engagement_score: float
    renewal_urgency: float
    revenue_at_risk: float
    churned: int | None = None
