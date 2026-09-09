"""Versioned accounting serialization. Business payloads never use this codec."""

from dataclasses import asdict
import json

from ...errors import CorruptHistory
from ...domain.journal import LotPolicy, LotSelection, Price
from ...journal.normalization import json_text
from ...domain.records import PostingRecord



def selections_json(selections: tuple[LotSelection, ...]) -> str:
    return json_text({"format": 1, "items": [asdict(item) for item in selections]})


def read_selections(value: str) -> tuple[LotSelection, ...]:
    try:
        data = json.loads(value)
        if (not isinstance(data, dict) or set(data) != {"format", "items"}
                or type(data["format"]) is not int or data["format"] != 1 or not isinstance(data["items"], list)):
            raise ValueError("unknown lot-selection format")
        if any(not isinstance(item, dict) or set(item) != {"lot_id", "quantity"} for item in data["items"]):
            raise ValueError("invalid lot-selection fields")
        items = tuple(LotSelection(**item) for item in data["items"])
        if len({item.lot_id for item in items}) != len(items):
            raise ValueError("duplicate selected lot identity")
        return items
    except (ValueError, TypeError, KeyError) as exc:
        raise CorruptHistory("invalid stored lot selections") from exc


def read_posting(row) -> PostingRecord:
    try:
        selections = read_selections(row["lot_selections_json"])
        policy = None
        if row["lot_operation"]:
            if row["cost_includes_fee"] not in (0, 1):
                raise ValueError("invalid stored cost policy")
            policy = LotPolicy(
                row["lot_operation"], row["fee_minor"], row["rounding"], row["fee_rounding"],
                row["fee_basis"], bool(row["cost_includes_fee"]), selections, row["lot_id"],
            )
        elif selections:
            raise ValueError("selections require a lot policy")
        price = None if row["price_scaled"] is None else Price(row["price_scaled"], row["price_scale"])
        return PostingRecord(
            row["posting_id"], row["portfolio_id"], row["transaction_id"], row["posting_key"],
            row["ordinal"], row["account_id"], row["amount_minor"], row["instrument_code"],
            row["quantity_delta"], price, policy, row["reverses_posting_id"],
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise CorruptHistory("invalid stored posting", posting_id=row["posting_id"]) from exc


def posting_values(posting_id, portfolio_id, transaction_id, ordinal, posting, recorded_at):
    policy = posting.lot
    return dict(
        posting_id=posting_id, portfolio_id=portfolio_id, transaction_id=transaction_id,
        posting_key=posting.posting_key, ordinal=ordinal, account_id=posting.account_id,
        amount_minor=posting.amount_minor, instrument_code=posting.instrument_code,
        quantity_delta=posting.quantity_delta, price_scaled=posting.price.scaled if posting.price else None,
        price_scale=posting.price.scale if posting.price else None, reverses_posting_id=None,
        lot_operation=policy.operation if policy else None, lot_id=policy.lot_id if policy else None,
        fee_minor=policy.fee_minor if policy else None, rounding=policy.rounding if policy else None,
        fee_rounding=policy.fee_rounding if policy else None, fee_basis=policy.fee_basis if policy else None,
        cost_includes_fee=int(policy.cost_includes_fee) if policy else None,
        lot_selections_json=selections_json(policy.selections if policy else ()), created_at=recorded_at,
    )
