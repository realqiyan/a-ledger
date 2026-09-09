"""Coverage rules shared by corrections and final execution settlement."""

from ..errors import ReservationConflict


def validate_coverage(reservations, projection):
    amounts, allowances, quantities, open_quantities = {}, {}, {}, {}
    for reservation in reservations:
        if reservation.status != "ACTIVE":
            continue
        if reservation.kind == "AMOUNT":
            account = reservation.account_id
            amounts[account] = amounts.get(account, 0) + reservation.amount_minor
            allowances[account] = max(allowances.get(account, 0), reservation.supplemental_availability_minor)
        else:
            key = reservation.account_id, reservation.instrument_code
            quantities[key] = quantities.get(key, 0) + reservation.quantity
    for lot in projection.remaining_lots:
        if lot.quantity > 0:
            key = lot.account_id, lot.instrument_code
            open_quantities[key] = open_quantities.get(key, 0) + lot.quantity
    for account, amount in amounts.items():
        if projection.account_balances.get(account, 0) + allowances[account] < amount:
            raise ReservationConflict("outstanding amount reservations exceed final availability", account_id=account)
    for (account, instrument), quantity in quantities.items():
        if open_quantities.get((account, instrument), 0) < quantity:
            raise ReservationConflict("outstanding quantity reservations exceed final positive open quantity",
                                      account_id=account, instrument_code=instrument)
