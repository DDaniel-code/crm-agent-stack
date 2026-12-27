"""Contacts and follow-up records for a customer."""

from __future__ import annotations

from app.core.exceptions import CustomerNotFoundError, DataValidationError, RecordNotFoundError
from app.models.crm import Contact, ContactInput, FollowUp, FollowUpInput, User
from app.repositories.crm_repository import CrmRepository
from app.repositories.customer_repository import CustomerRepository


class EngagementService:
    def __init__(self, customers: CustomerRepository, crm: CrmRepository):
        self.customers = customers
        self.crm = crm

    def _require_customer(self, customer_id: str) -> None:
        if not self.customers.exists(customer_id):
            raise CustomerNotFoundError(f"Customer {customer_id!r} was not found")

    def _require_contact(self, contact_id: int) -> Contact:
        contact = self.crm.get_contact(contact_id)
        if contact is None:
            raise RecordNotFoundError(f"Contact {contact_id} was not found")
        return contact

    # ------------------------------------------------------------ contacts

    def list_contacts(self, customer_id: str) -> list[Contact]:
        self._require_customer(customer_id)
        return self.crm.list_contacts(customer_id)

    def add_contact(self, customer_id: str, data: ContactInput, user: User) -> Contact:
        self._require_customer(customer_id)
        contact_id = self.crm.save_contact(customer_id, data.model_dump(), user.username)
        return self._require_contact(contact_id)

    def update_contact(self, contact_id: int, data: ContactInput, user: User) -> Contact:
        contact = self._require_contact(contact_id)
        self.crm.save_contact(contact.customer_id, data.model_dump(), user.username, contact_id)
        return self._require_contact(contact_id)

    def delete_contact(self, contact_id: int) -> None:
        self._require_contact(contact_id)
        self.crm.delete_contact(contact_id)

    # ----------------------------------------------------------- follow-ups

    def list_follow_ups(self, customer_id: str) -> list[FollowUp]:
        self._require_customer(customer_id)
        return self.crm.list_follow_ups(customer_id)

    def add_follow_up(self, customer_id: str, data: FollowUpInput, user: User) -> FollowUp:
        self._require_customer(customer_id)
        if data.contact_id is not None:
            contact = self._require_contact(data.contact_id)
            if contact.customer_id != customer_id:
                raise DataValidationError("That contact belongs to another customer")
        fields = data.model_dump()
        fields["occurred_on"] = data.occurred_on.isoformat()
        fields["next_step_due"] = data.next_step_due.isoformat() if data.next_step_due else None
        follow_up = self.crm.get_follow_up(self.crm.add_follow_up(customer_id, fields, user.username))
        assert follow_up is not None
        return follow_up

    def open_next_steps(self) -> list[FollowUp]:
        return self.crm.list_open_next_steps()

    def complete_next_step(self, follow_up_id: int, user: User) -> FollowUp:
        follow_up = self.crm.get_follow_up(follow_up_id)
        if follow_up is None:
            raise RecordNotFoundError(f"Follow-up {follow_up_id} was not found")
        if not follow_up.next_step:
            raise DataValidationError("This follow-up has no next step")
        if follow_up.next_step_done_at is None:
            self.crm.complete_next_step(follow_up_id, user.username)
        updated = self.crm.get_follow_up(follow_up_id)
        assert updated is not None
        return updated
