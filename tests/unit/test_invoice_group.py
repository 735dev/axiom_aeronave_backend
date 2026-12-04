from uuid import uuid4

from app.services.invoice_service import invoice_number
from app.utils.invoices import grouping_error


def test_one_client_and_only_operations():
    client = uuid4()
    assert grouping_error([(True, client), (True, client)]) is None


def test_two_clients_cannot_share_an_invoice():
    message = grouping_error([(True, uuid4()), (True, uuid4())])
    assert message is not None
    assert "mismo cliente" in message


def test_a_child_ticket_stays_out():
    message = grouping_error([(True, uuid4()), (False, uuid4())])
    assert message is not None
    assert "operación" in message


def test_an_operation_without_a_client_cannot_be_grouped():
    message = grouping_error([(True, None)])
    assert message is not None


def test_invoice_numbers_keep_four_digits():
    assert invoice_number(1) == "FAC-0001"
    assert invoice_number(42) == "FAC-0042"
